"""
Grok AI Central Intelligence Service

Secure xAI API client for the Grok AI Trading Brain.
All API keys remain server-side. Implements retry, timeout, error handling,
usage monitoring, and structured response validation.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Union
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.core.config import settings

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)


# ============================================================================
# Grok API Models
# ============================================================================

class GrokMessage(BaseModel):
    role: str  # "system", "user", "assistant", "tool"
    content: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    tool_call_id: Optional[str] = None
    name: Optional[str] = None


class GrokTool(BaseModel):
    type: str = "function"
    function: Dict[str, Any]


class GrokRequest(BaseModel):
    model: str
    messages: List[GrokMessage]
    tools: Optional[List[GrokTool]] = None
    tool_choice: Optional[Union[str, Dict[str, str]]] = None
    temperature: float = 0.1
    max_tokens: int = 4096
    stream: bool = False


class GrokUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0


class GrokChoice(BaseModel):
    index: int
    message: GrokMessage
    finish_reason: Optional[str] = None


class GrokResponse(BaseModel):
    id: str
    object: str
    created: int
    model: str
    choices: List[GrokChoice]
    usage: Optional[GrokUsage] = None


# ============================================================================
# Internal Models
# ============================================================================

@dataclass
class GrokCallResult:
    success: bool
    response: Optional[GrokResponse] = None
    error: Optional[str] = None
    error_code: Optional[str] = None
    latency_ms: float = 0.0
    tokens_used: int = 0
    cost_usd: float = 0.0


@dataclass
class GrokServiceMetrics:
    total_calls: int = 0
    successful_calls: int = 0
    failed_calls: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    total_latency_ms: float = 0.0
    last_call_at: Optional[datetime] = None
    errors_by_code: Dict[str, int] = field(default_factory=dict)


# ============================================================================
# Grok Service
# ============================================================================

class GrokService:
    """
    Secure xAI Grok API client for the AI Trading Brain.
    
    Features:
    - Server-side API key only (never exposed to frontend)
    - Retry with exponential backoff
    - Timeout handling
    - Structured response validation
    - Usage monitoring & cost tracking
    - Rate limit handling
    - Comprehensive error handling
    """

    def __init__(self):
        self.api_key = settings.XAI_API_KEY
        self.model = settings.XAI_MODEL or "grok-2-latest"
        self.base_url = "https://api.x.ai/v1"
        
        if not self.api_key:
            logger.warning("XAI_API_KEY not configured - Grok service will not work")
        
        # Cost tracking (approximate, update based on actual pricing)
        self.cost_per_1k_prompt_tokens = 0.002  # $0.002 per 1K prompt tokens
        self.cost_per_1k_completion_tokens = 0.006  # $0.006 per 1K completion tokens
        
        self.metrics = GrokServiceMetrics()
        self._client: Optional[httpx.AsyncClient] = None
        self._lock = asyncio.Lock()

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client with connection pooling."""
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                timeout=httpx.Timeout(60.0, connect=10.0),
                limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
            )
        return self._client

    async def close(self):
        """Close the HTTP client."""
        if self._client and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    def _calculate_cost(self, usage: Optional[GrokUsage]) -> float:
        """Calculate approximate cost in USD."""
        if not usage:
            return 0.0
        prompt_cost = (usage.prompt_tokens / 1000) * self.cost_per_1k_prompt_tokens
        completion_cost = (usage.completion_tokens / 1000) * self.cost_per_1k_completion_tokens
        return prompt_cost + completion_cost

    def _update_metrics(self, result: GrokCallResult):
        """Update service metrics."""
        self.metrics.total_calls += 1
        self.metrics.total_latency_ms += result.latency_ms
        self.metrics.last_call_at = datetime.now(IST)
        
        if result.success:
            self.metrics.successful_calls += 1
            if result.response and result.response.usage:
                self.metrics.total_tokens += result.response.usage.total_tokens
                self.metrics.total_cost_usd += result.cost_usd
        else:
            self.metrics.failed_calls += 1
            if result.error_code:
                self.metrics.errors_by_code[result.error_code] = \
                    self.metrics.errors_by_code.get(result.error_code, 0) + 1

    async def chat_completion(
        self,
        messages: List[Dict[str, Any]],
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[Union[str, Dict[str, str]]] = None,
        temperature: float = 0.1,
        max_tokens: int = 4096,
        max_retries: int = 3,
        base_delay: float = 1.0,
    ) -> GrokCallResult:
        """
        Execute a chat completion with retry logic and error handling.
        
        Args:
            messages: List of message dicts with role and content
            tools: Optional list of function definitions for function calling
            tool_choice: "auto", "none", or specific function name
            temperature: Sampling temperature (0.0-2.0)
            max_tokens: Maximum tokens in response
            max_retries: Maximum retry attempts
            base_delay: Base delay for exponential backoff
            
        Returns:
            GrokCallResult with success status, response, or error
        """
        if not self.api_key:
            return GrokCallResult(
                success=False,
                error="XAI_API_KEY not configured",
                error_code="MISSING_API_KEY",
            )

        # Prepare request
        grok_messages = [GrokMessage(**msg) for msg in messages]
        grok_tools = [GrokTool(**t) for t in tools] if tools else None
        
        request = GrokRequest(
            model=self.model,
            messages=grok_messages,
            tools=grok_tools,
            tool_choice=tool_choice,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        client = await self._get_client()
        url = "/chat/completions"
        
        last_error = None
        
        for attempt in range(max_retries + 1):
            start_time = time.perf_counter()
            
            try:
                response = await client.post(
                    url,
                    json=request.model_dump(exclude_none=True, by_alias=True),
                )
                
                latency_ms = (time.perf_counter() - start_time) * 1000
                
                if response.status_code == 200:
                    data = response.json()
                    try:
                        grok_response = GrokResponse(**data)
                        result = GrokCallResult(
                            success=True,
                            response=grok_response,
                            latency_ms=latency_ms,
                            tokens_used=grok_response.usage.total_tokens if grok_response.usage else 0,
                            cost_usd=self._calculate_cost(grok_response.usage),
                        )
                        self._update_metrics(result)
                        return result
                    except ValidationError as e:
                        logger.error(f"Grok response validation failed: {e}")
                        return GrokCallResult(
                            success=False,
                            error=f"Response validation failed: {e}",
                            error_code="VALIDATION_ERROR",
                            latency_ms=latency_ms,
                        )
                
                elif response.status_code == 429:
                    # Rate limited - retry with backoff
                    retry_after = response.headers.get("Retry-After")
                    delay = float(retry_after) if retry_after else base_delay * (2 ** attempt)
                    logger.warning(f"Grok rate limited, retrying in {delay}s (attempt {attempt + 1})")
                    await asyncio.sleep(delay)
                    continue
                
                elif response.status_code == 401:
                    return GrokCallResult(
                        success=False,
                        error="Invalid or expired xAI API key",
                        error_code="UNAUTHORIZED",
                        latency_ms=latency_ms,
                    )
                
                elif response.status_code >= 500:
                    # Server error - retry
                    delay = base_delay * (2 ** attempt)
                    logger.warning(f"Grok server error {response.status_code}, retrying in {delay}s")
                    await asyncio.sleep(delay)
                    continue
                
                else:
                    # Other client errors - don't retry
                    error_text = response.text
                    return GrokCallResult(
                        success=False,
                        error=f"Grok API error {response.status_code}: {error_text}",
                        error_code=f"HTTP_{response.status_code}",
                        latency_ms=latency_ms,
                    )
            
            except httpx.TimeoutException:
                latency_ms = (time.perf_counter() - start_time) * 1000
                last_error = "Request timeout"
                logger.warning(f"Grok request timeout (attempt {attempt + 1})")
                if attempt < max_retries:
                    await asyncio.sleep(base_delay * (2 ** attempt))
                    continue
                return GrokCallResult(
                    success=False,
                    error="Request timeout after retries",
                    error_code="TIMEOUT",
                    latency_ms=latency_ms,
                )
            
            except httpx.NetworkError as e:
                latency_ms = (time.perf_counter() - start_time) * 1000
                last_error = str(e)
                logger.warning(f"Grok network error: {e} (attempt {attempt + 1})")
                if attempt < max_retries:
                    await asyncio.sleep(base_delay * (2 ** attempt))
                    continue
                return GrokCallResult(
                    success=False,
                    error=f"Network error: {e}",
                    error_code="NETWORK_ERROR",
                    latency_ms=latency_ms,
                )
            
            except Exception as e:
                latency_ms = (time.perf_counter() - start_time) * 1000
                logger.exception(f"Unexpected error calling Grok API: {e}")
                return GrokCallResult(
                    success=False,
                    error=f"Unexpected error: {e}",
                    error_code="UNEXPECTED_ERROR",
                    latency_ms=latency_ms,
                )
        
        # All retries exhausted
        return GrokCallResult(
            success=False,
            error=f"Max retries exceeded. Last error: {last_error}",
            error_code="MAX_RETRIES_EXCEEDED",
            latency_ms=0.0,
        )

    async def structured_completion(
        self,
        messages: List[Dict[str, Any]],
        response_schema: Dict[str, Any],
        temperature: float = 0.1,
        max_tokens: int = 4096,
    ) -> GrokCallResult:
        """
        Get a structured JSON response validated against a schema.
        
        Uses function calling to enforce schema compliance.
        """
        schema_tool = {
            "type": "function",
            "function": {
                "name": "structured_response",
                "description": "Return a structured response matching the required schema",
                "parameters": response_schema,
            }
        }
        
        result = await self.chat_completion(
            messages=messages,
            tools=[schema_tool],
            tool_choice={"type": "function", "function": {"name": "structured_response"}},
            temperature=temperature,
            max_tokens=max_tokens,
        )
        
        if not result.success or not result.response:
            return result
        
        # Extract structured response from tool call
        try:
            message = result.response.choices[0].message
            if message.tool_calls:
                for tool_call in message.tool_calls:
                    if tool_call.get("function", {}).get("name") == "structured_response":
                        args = json.loads(tool_call["function"]["arguments"])
                        # Return the structured data as a special response
                        return GrokCallResult(
                            success=True,
                            response=result.response,
                            error=None,
                            latency_ms=result.latency_ms,
                            tokens_used=result.tokens_used,
                            cost_usd=result.cost_usd,
                        )
            return GrokCallResult(
                success=False,
                error="No structured response in tool call",
                error_code="NO_STRUCTURED_RESPONSE",
            )
        except Exception as e:
            return GrokCallResult(
                success=False,
                error=f"Failed to parse structured response: {e}",
                error_code="PARSE_ERROR",
            )

    def get_metrics(self) -> Dict[str, Any]:
        """Get service metrics for monitoring."""
        return {
            "total_calls": self.metrics.total_calls,
            "successful_calls": self.metrics.successful_calls,
            "failed_calls": self.metrics.failed_calls,
            "success_rate": (
                self.metrics.successful_calls / self.metrics.total_calls 
                if self.metrics.total_calls > 0 else 0
            ),
            "total_tokens": self.metrics.total_tokens,
            "total_cost_usd": round(self.metrics.total_cost_usd, 6),
            "avg_latency_ms": (
                self.metrics.total_latency_ms / self.metrics.total_calls 
                if self.metrics.total_calls > 0 else 0
            ),
            "last_call_at": self.metrics.last_call_at.isoformat() if self.metrics.last_call_at else None,
            "errors_by_code": self.metrics.errors_by_code,
        }

    def _build_reasoning_context(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Build a comprehensive Reasoning_Context payload for Grok from the raw market data.
        Synthesizes technicals, historical trends, and news into a structured briefing.
        """
        symbols = payload.get('symbols', {})
        news_summary = payload.get('news_summary', [])
        
        # Find the best symbol (highest confidence with actionable signal)
        best_symbol = None
        best_signal = None
        best_confidence = -1
        
        for symbol, signal in symbols.items():
            confidence = signal.get('confidence', 0)
            action = signal.get('action', 'WAIT')
            if action in ('LONG_SETUP', 'SHORT_SETUP', 'LONG', 'SHORT') and confidence > best_confidence:
                best_confidence = confidence
                best_symbol = symbol
                best_signal = signal
        
        # If no actionable signal, use the first symbol
        if not best_symbol and symbols:
            best_symbol = list(symbols.keys())[0]
            best_signal = symbols[best_symbol]
        
        if not best_symbol:
            return {
                "historical_regime": "No data available",
                "technical_consensus": "No indicators available",
                "key_levels": "No price data available",
                "news_sentiment": "No news available",
                "symbol": "NIFTY",
                "current_price": 0,
                "action": "WAIT",
            }
        
        indicators = best_signal.get('indicators', {})
        trend = best_signal.get('trend', 'NEUTRAL')
        momentum = best_signal.get('momentum', 'NEUTRAL')
        spot = best_signal.get('spot', 0)
        
        # Build Historical Regime
        regime_parts = []
        if trend != 'NEUTRAL':
            regime_parts.append(f"Daily trend is {trend}")
        if momentum != 'NEUTRAL':
            regime_parts.append(f"Live momentum is {momentum}")
        historical_regime = ". ".join(regime_parts) if regime_parts else "Trend and momentum are neutral"
        
        # Build Technical Consensus
        tech_parts = []
        trend_indicators = ['ema_9', 'ema_21', 'ema_50', 'ema_200', 'supertrend']
        bullish_count = 0
        bearish_count = 0
        for ind_name in trend_indicators:
            if ind_name in indicators:
                sig = indicators[ind_name].get('signal', 'NEUTRAL')
                if sig == 'BULLISH':
                    bullish_count += 1
                elif sig == 'BEARISH':
                    bearish_count += 1
        
        total_trend = bullish_count + bearish_count
        if total_trend > 0:
            pct = max(bullish_count, bearish_count) / total_trend * 100
            direction = "Bullish" if bullish_count > bearish_count else "Bearish"
            tech_parts.append(f"Trend indicators: {pct:.0f}% {direction}")
        
        # Momentum indicators
        rsi_val = indicators.get('rsi_14', {}).get('value', 50)
        rsi_signal = indicators.get('rsi_14', {}).get('signal', 'NEUTRAL')
        if rsi_signal != 'NEUTRAL':
            tech_parts.append(f"RSI({rsi_val:.0f}) showing {rsi_signal.lower()}")
        else:
            tech_parts.append(f"RSI({rsi_val:.0f}) neutral")
        
        # MACD
        macd_sig = indicators.get('macd', {}).get('signal', 'NEUTRAL')
        if macd_sig != 'NEUTRAL':
            tech_parts.append(f"MACD {macd_sig.lower()}")
        
        # Bollinger band tightness (support/resistance + choppiness detection)
        bb_upper = None
        bb_lower = None
        bb_middle = None
        bb_raw = indicators.get('bollinger', {})
        bb_meta = bb_raw.get('metadata') or {}
        bb_value = bb_raw.get('value')
        if isinstance(bb_value, dict):
            bb_upper = bb_value.get('upper')
            bb_lower = bb_value.get('lower')
            bb_middle = bb_value.get('middle')
        if bb_meta:
            bb_upper = bb_upper if bb_upper is not None else bb_meta.get('upper')
            bb_lower = bb_lower if bb_lower is not None else bb_meta.get('lower')
            bb_middle = bb_middle if bb_middle is not None else bb_meta.get('middle')
        bb_width_pct = None
        if bb_upper and bb_lower and bb_middle:
            bb_width_pct = (bb_upper - bb_lower) / bb_middle * 100

        # ADX
        adx_val = indicators.get('adx', {}).get('value', 0)
        if adx_val:
            if adx_val < 20:
                choppy = f"ADX({adx_val:.0f}) below 20 indicates choppy/weak trend"
                if bb_width_pct is not None and bb_width_pct < 1.5:
                    choppy += f", Bollinger Bands are tight (width {bb_width_pct:.2f}%)"
                tech_parts.append(choppy)
            elif adx_val > 25:
                tech_parts.append(f"ADX({adx_val:.0f}) indicates strong trend")
            else:
                tech_parts.append(f"ADX({adx_val:.0f}) indicates developing trend")
        
        technical_consensus = ". ".join(tech_parts) if tech_parts else "Technical indicators mixed"
        
        # Build Key Levels
        levels_parts = []
        ema_50 = indicators.get('ema_50', {}).get('value')
        ema_21 = indicators.get('ema_21', {}).get('value')
        ema_9 = indicators.get('ema_9', {}).get('value')
        bollinger = indicators.get('bollinger', {}).get('value')
        atr = indicators.get('atr_14', {}).get('value')
        vwap = indicators.get('vwap', {}).get('value')
        
        if ema_50 and spot:
            diff = ((spot - ema_50) / ema_50) * 100
            if abs(diff) < 0.5:
                levels_parts.append(f"Price bouncing off EMA 50 at {ema_50:.0f}")
            elif diff > 0:
                levels_parts.append(f"Price {diff:.1f}% above EMA 50 ({ema_50:.0f})")
            else:
                levels_parts.append(f"Price {abs(diff):.1f}% below EMA 50 ({ema_50:.0f})")
        
        if ema_21 and spot:
            diff = ((spot - ema_21) / ema_21) * 100
            if abs(diff) < 0.3:
                levels_parts.append(f"Price near EMA 21 at {ema_21:.0f}")
        
        # Support/Resistance from Bollinger bands
        if bb_upper and spot:
            dist = ((bb_upper - spot) / spot) * 100
            levels_parts.append(f"Next resistance (BB upper): {bb_upper:.0f} ({dist:.1f}% away)")
        if bb_lower and spot:
            dist = ((spot - bb_lower) / spot) * 100
            levels_parts.append(f"Next support (BB lower): {bb_lower:.0f} ({dist:.1f}% away)")
        
        if atr:
            levels_parts.append(f"ATR(14): {atr:.1f} (expected daily range)")
        
        if vwap and spot:
            diff = ((spot - vwap) / vwap) * 100
            levels_parts.append(f"VWAP: {vwap:.0f} ({'above' if diff > 0 else 'below'} by {abs(diff):.1f}%)")
        
        key_levels = ". ".join(levels_parts) if levels_parts else "Key levels not available"
        
        # Build News Sentiment
        news_parts = []
        if news_summary:
            positive = sum(1 for n in news_summary if n.get('sentiment') == 'positive')
            negative = sum(1 for n in news_summary if n.get('sentiment') == 'negative')
            neutral = sum(1 for n in news_summary if n.get('sentiment') == 'neutral')
            
            if positive > negative:
                news_parts.append(f"News sentiment bullish ({positive} positive, {negative} negative, {neutral} neutral)")
            elif negative > positive:
                news_parts.append(f"News sentiment bearish ({positive} positive, {negative} negative, {neutral} neutral)")
            else:
                news_parts.append(f"News sentiment neutral ({positive} positive, {negative} negative, {neutral} neutral)")
            
            # Add top headline
            if news_summary:
                top = news_summary[0].get('title', '')
                if top:
                    news_parts.append(f"Top headline: {top[:100]}")
        else:
            news_parts.append("No major news events today")
        
        news_sentiment = ". ".join(news_parts)
        
        return {
            "historical_regime": historical_regime,
            "technical_consensus": technical_consensus,
            "key_levels": key_levels,
            "news_sentiment": news_sentiment,
            "symbol": best_symbol,
            "current_price": spot,
            "action": best_signal.get('action', 'WAIT'),
            "confidence": best_confidence,
            "trend": trend,
            "momentum": momentum,
            "raw_indicators": indicators,
            "raw_news": news_summary[:3],
        }

    async def analyze_market(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Analyze market data and return trading decision with detailed explainable reasoning.
        
        Args:
            payload: Compressed market data from build_grok_payload()
            
        Returns:
            Dict with action, strike, entry, sl, target, predicted_spot, and detailed reasoning fields
        """
        if not self.api_key:
            return {
                "action": "WAIT",
                "error": "Grok API key not configured",
                "strike": None,
                "entry": None,
                "sl": None,
                "target": None,
                "predicted_spot": None,
                "confidence": 0,
                "technical_reason": "Grok API not configured",
                "news_reason": "",
                "risk_reason": "",
                "final_summary": "Grok API not configured",
                "time_horizon_minutes": 0,
                "trigger_condition": "",
            }
        
        # Build the reasoning context
        reasoning_ctx = self._build_reasoning_context(payload)
        
        # Build system prompt for market analysis with detailed reasoning requirements
        system_prompt = """You are an expert quantitative options trader and risk manager for Indian markets (NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY).
Analyze the provided market data and output a JSON response with a DETAILED, step-by-step reasoning.

NEVER use vague terms like "Insufficient Evidence", "Not enough data", or generic "Bearish/Bullish" without explanation.
You MUST explain your exact thought process with specific indicator values and levels.

DATA PROVIDED:
- Historical Regime: Trend context from Yahoo Finance 15m historical (60 days)
- Technical Consensus: Aggregated view from 150+ indicators grouped by category
- Key Levels: Critical support/resistance, EMAs, Bollinger Bands, ATR, VWAP
- News Sentiment: Macro and market news with sentiment classification

RULES:
1. ONLY trade when historical trend aligns with live momentum AND technical consensus supports it
2. Use ATR for position sizing: SL = 1.5 ATR, Target = 3 ATR (2:1 R:R minimum)
3. Select ATM or nearest OTM strike based on predicted move
4. Consider news sentiment as confirmation, not primary signal
5. If WAIT, you MUST specify exactly what conditions you are waiting for
6. Output MUST be valid JSON matching the schema exactly

OUTPUT SCHEMA:
{
  "action": "LONG" | "SHORT" | "WAIT",
  "symbol": "NIFTY" | "BANKNIFTY" | "FINNIFTY" | "MIDCPNIFTY",
  "strike": number,
  "entry": number,
  "sl": number,
  "target": number,
  "predicted_spot": number,
  "confidence": 0-1,
  "technical_reason": "Detailed explanation of trend, momentum, and key levels with specific indicator values",
  "news_reason": "Explanation of how macro/news affected this decision",
  "risk_reason": "Explanation of the risk-to-reward logic, position sizing, and invalidation levels",
  "final_summary": "A 2-sentence summary of why you chose this direction",
  "time_horizon_minutes": number,
  "trigger_condition": "Specific entry trigger (e.g., 'Entry if 15m candle closes above 25890')"
}"""
        
        # Build user message with the structured reasoning context
        import json
        user_content = f"""Based on this market context for {reasoning_ctx['symbol']}:

HISTORICAL REGIME:
{reasoning_ctx['historical_regime']}

TECHNICAL CONSENSUS:
{reasoning_ctx['technical_consensus']}

KEY LEVELS:
{reasoning_ctx['key_levels']}

NEWS SENTIMENT:
{reasoning_ctx['news_sentiment']}

CURRENT PRICE: {reasoning_ctx['current_price']}
LOCAL ENGINE SIGNAL: {reasoning_ctx['action']} (confidence: {reasoning_ctx['confidence']:.2f})

Provide your output in the exact JSON format specified. If the decision is WAIT, the trigger_condition must explain exactly what you are waiting for (e.g., "Waiting for RSI to cross above 50 and price to break 15m resistance at 25920")."""
        
        # Define response schema for structured output
        response_schema = {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["LONG", "SHORT", "WAIT"]},
                "symbol": {"type": "string", "enum": ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"]},
                "strike": {"type": "number"},
                "entry": {"type": "number"},
                "sl": {"type": "number"},
                "target": {"type": "number"},
                "predicted_spot": {"type": "number"},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "technical_reason": {"type": "string"},
                "news_reason": {"type": "string"},
                "risk_reason": {"type": "string"},
                "final_summary": {"type": "string"},
                "time_horizon_minutes": {"type": "number"},
                "trigger_condition": {"type": "string"},
            },
            "required": ["action", "symbol", "strike", "entry", "sl", "target", "predicted_spot", "confidence", "technical_reason", "news_reason", "risk_reason", "final_summary", "time_horizon_minutes", "trigger_condition"],
        }
        
        result = await self.structured_completion(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            response_schema=response_schema,
            temperature=0.1,
            max_tokens=3000,
        )
        
        if not result.success:
            logger.error(f"Grok analyze_market failed: {result.error}")
            return {
                "action": "WAIT",
                "error": result.error,
                "strike": None,
                "entry": None,
                "sl": None,
                "target": None,
                "predicted_spot": None,
                "confidence": 0,
                "technical_reason": f"Grok error: {result.error}",
                "news_reason": "",
                "risk_reason": "",
                "final_summary": "Grok API error",
                "time_horizon_minutes": 0,
                "trigger_condition": "",
            }
        
        # Parse the structured response
        try:
            message = result.response.choices[0].message
            if message.tool_calls:
                for tool_call in message.tool_calls:
                    if tool_call.get("function", {}).get("name") == "structured_response":
                        args = json.loads(tool_call["function"]["arguments"])
                        return args
        except Exception as e:
            logger.error(f"Failed to parse Grok structured response: {e}")
        
        return {
            "action": "WAIT",
            "error": "Failed to parse Grok response",
            "strike": None,
            "entry": None,
            "sl": None,
            "target": None,
            "predicted_spot": None,
            "confidence": 0,
            "technical_reason": "Parse error",
            "news_reason": "",
            "risk_reason": "",
            "final_summary": "Failed to parse Grok response",
            "time_horizon_minutes": 0,
            "trigger_condition": "",
        }

    async def health_check(self) -> Dict[str, Any]:
        """Check Grok API connectivity."""
        if not self.api_key:
            return {"healthy": False, "reason": "API key not configured"}
        
        result = await self.chat_completion(
            messages=[{"role": "user", "content": "Health check - respond with OK"}],
            max_tokens=10,
            temperature=0,
            max_retries=1,
        )
        
        return {
            "healthy": result.success,
            "latency_ms": result.latency_ms if result.success else None,
            "error": result.error if not result.success else None,
        }


# ============================================================================
# Singleton Instance
# ============================================================================

_grok_service: Optional[GrokService] = None


def get_grok_service() -> GrokService:
    """Get or create the singleton Grok service instance."""
    global _grok_service
    if _grok_service is None:
        _grok_service = GrokService()
    return _grok_service
