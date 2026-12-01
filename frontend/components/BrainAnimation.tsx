"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import { useAISignals, useMarketQuotes, useMarketStatus } from "@/lib/hooks";

// Realistic 3D Human Brain with Neural Electrical Activity
// Optimized for trading command center - GPU-friendly, device-aware, accessible
// Features: rotating brain, neural connections, electrical pulses, market data
// transmission, AI analysis activation, signal generation.

const NEURAL_COLOR = "#00F0FF";
const ANALYSIS_COLOR = "#A855F7";
const SIGNAL_COLOR = "#00FF66";

type SignalLike = {
  signal?: string;
  timestamp?: string | Date;
};

type QuoteLike = {
  updated_at?: string;
};

type Pulse = {
  active: boolean;
  progress: number;
};

type NeuronSeed = {
  position: [number, number, number];
  baseOpacity: number;
  pulsePhase: number;
};

type BrainSceneProps = {
  speed: number;
  reducedMotion: boolean;
  aiActive: boolean;
  marketOpen: boolean;
  particleCount: number;
  useReducedQuality: boolean;
  signals: SignalLike[];
  quotes: Record<string, QuoteLike>;
  isFyersConnected: boolean;
};

/** Advance a pulse by a fixed amount, resetting it when it completes. */
function advancePulse(pulse: Pulse, amount: number) {
  if (!pulse.active) return;
  pulse.progress += amount;
  if (pulse.progress >= 1) {
    pulse.active = false;
    pulse.progress = 0;
  }
}

/**
 * Evenly distribute `count` points on a sphere using the golden angle so the
 * cloud never clumps and stays stable between renders.
 */
function buildNeuralCloud(count: number, radius = 2.05, jitter = 0.4): THREE.Vector3[] {
  const points: THREE.Vector3[] = [];
  const goldenAngle = 2.399963229728653;

  for (let i = 0; i < count; i++) {
    const y = 1 - (i / Math.max(1, count - 1)) * 2;
    const ringRadius = Math.sqrt(Math.max(0, 1 - y * y));
    const theta = i * goldenAngle;
    const r = radius + Math.random() * jitter;

    points.push(
      new THREE.Vector3(
        Math.cos(theta) * ringRadius * r,
        y * r,
        Math.sin(theta) * ringRadius * r
      )
    );
  }

  return points;
}

function toFloat32(points: THREE.Vector3[]): Float32Array {
  const array = new Float32Array(points.length * 3);
  points.forEach((point, index) => {
    array[index * 3] = point.x;
    array[index * 3 + 1] = point.y;
    array[index * 3 + 2] = point.z;
  });
  return array;
}

/** Connect each point to its k nearest neighbours within maxDistance. */
function buildConnections(
  points: THREE.Vector3[],
  k: number,
  maxDistance: number
): Float32Array {
  const vertices: number[] = [];
  const maxDistSq = maxDistance * maxDistance;

  for (let i = 0; i < points.length; i++) {
    const best: Array<{ index: number; distSq: number }> = [];

    for (let j = i + 1; j < points.length; j++) {
      const distSq = points[i].distanceToSquared(points[j]);
      if (distSq > maxDistSq) continue;

      if (best.length < k) {
        best.push({ index: j, distSq });
        best.sort((a, b) => a.distSq - b.distSq);
      } else if (distSq < best[best.length - 1].distSq) {
        best[best.length - 1] = { index: j, distSq };
        best.sort((a, b) => a.distSq - b.distSq);
      }
    }

    for (const { index } of best) {
      const a = points[i];
      const b = points[index];
      vertices.push(a.x, a.y, a.z, b.x, b.y, b.z);
    }
  }

  return new Float32Array(vertices);
}

/**
 * The animated scene. Lives inside <Canvas> so it can use useFrame, which is
 * what drives every pulse instead of a manual requestAnimationFrame loop.
 */
function BrainScene({
  speed,
  reducedMotion,
  aiActive,
  marketOpen,
  particleCount,
  useReducedQuality,
  signals,
  quotes,
  isFyersConnected,
}: BrainSceneProps) {
  const brainRef = useRef<THREE.Mesh>(null);
  const neuralLinesRef = useRef<THREE.LineSegments>(null);
  const synapseRef = useRef<THREE.LineSegments>(null);
  const neuronRefs = useRef<Array<THREE.Mesh | null>>([]);

  const pulses = useRef<Record<"market" | "analysis" | "signal" | "execution", Pulse>>({
    market: { active: false, progress: 0 },
    analysis: { active: false, progress: 0 },
    signal: { active: false, progress: 0 },
    execution: { active: false, progress: 0 },
  });

  const neuronCount = useReducedQuality ? 80 : 200;
  const subdivisionLevel = useReducedQuality ? 3 : 4;

  const { cloudPositions, linePositions, synapsePositions, neuronSeeds } = useMemo(() => {
    const cloud = buildNeuralCloud(particleCount);
    // Neurons sit on the brain surface so they read as cortical activity.
    const neuronPoints = buildNeuralCloud(neuronCount, 2.02, 0.12);

    const seeds: NeuronSeed[] = neuronPoints.map((point) => ({
      position: [point.x, point.y, point.z],
      baseOpacity: 0.18 + Math.random() * 0.35,
      pulsePhase: Math.random() * Math.PI * 2,
    }));

    return {
      cloudPositions: toFloat32(cloud),
      linePositions: buildConnections(cloud, 2, 0.6),
      synapsePositions: buildConnections(neuronPoints, 2, 0.9),
      neuronSeeds: seeds,
    };
  }, [particleCount, neuronCount]);

  useFrame((state, delta) => {
    const speedMult = reducedMotion ? 0 : speed;
    const elapsed = state.clock.elapsedTime;
    const p = pulses.current;

    // Continuous 360-degree rotation - core brain animation
    if (brainRef.current) {
      brainRef.current.rotation.y += 0.005 * speedMult;
      brainRef.current.rotation.x += 0.002 * speedMult;
    }

    // Pulse progress (each pulse advanced exactly once per frame)
    advancePulse(p.market, delta * 2.5 * speedMult);
    advancePulse(p.analysis, delta * 2 * speedMult);
    advancePulse(p.signal, delta * 4 * speedMult);
    advancePulse(p.execution, delta * 5 * speedMult);

    // ============= REAL-TIME EVENT CONNECTORS =============

    // Market data transmission: live quotes arrive within the last 30s
    if (!p.market.active && !reducedMotion) {
      const hasRecentQuote = Object.values(quotes).some(
        (quote) =>
          quote.updated_at && Date.now() - new Date(quote.updated_at).getTime() < 30000
      );
      if (hasRecentQuote && isFyersConnected) {
        p.market.active = true;
        p.market.progress = 0;
      }
    }

    // AI analysis activation: a fresh signal was produced in the last 60s
    if (!p.analysis.active && !reducedMotion && signals.length > 0) {
      const hasRecentSignal = signals.some(
        (signal) =>
          signal.timestamp && Date.now() - new Date(signal.timestamp).getTime() < 60000
      );
      if (hasRecentSignal) {
        p.analysis.active = true;
        p.analysis.progress = 0;
      }
    }

    // Signal generation: a genuine (non-HOLD) AI signal is live
    if (!p.signal.active && !reducedMotion) {
      const hasLiveSignal = signals.some(
        (signal) => signal.signal && signal.signal !== "HOLD"
      );
      if (hasLiveSignal) {
        p.signal.active = true;
        p.signal.progress = 0;
      }
    }

    // ============= NEURAL ACTIVATION VISUALIZATION =============
    // One pass per neuron: continuous breathing plus the active event tint.
    neuronRefs.current.forEach((neuron, index) => {
      if (!neuron) return;
      const seed = neuronSeeds[index];
      if (!seed) return;

      const material = neuron.material as THREE.MeshBasicMaterial;
      const timeFactor = elapsed * 0.4 + seed.pulsePhase;

      let color = NEURAL_COLOR;
      let opacity = seed.baseOpacity + Math.sin(timeFactor * 1.2 + index) * 0.1;
      let boost = 1;

      if (p.signal.active) {
        color = SIGNAL_COLOR;
        opacity = Math.min(1, seed.baseOpacity + 0.4);
        boost = 1.35;
      } else if (p.analysis.active) {
        color = ANALYSIS_COLOR;
        opacity = Math.min(1, seed.baseOpacity + 0.35);
        boost = 1.25;
      } else if (p.market.active) {
        color = NEURAL_COLOR;
        opacity = Math.min(1, seed.baseOpacity + 0.4);
        boost = 1.3;
      }

      material.color.set(color);
      material.opacity = THREE.MathUtils.clamp(opacity, 0.08, 1);
      neuron.scale.set(
        (1 + Math.sin(timeFactor) * 0.08) * boost,
        (1 + Math.cos(timeFactor * 0.9) * 0.08) * boost,
        (1 + Math.sin(timeFactor * 1.15) * 0.08) * boost
      );
    });

    // ============= ROTATE NEURAL LINES SLOWLY =============
    if (neuralLinesRef.current) {
      neuralLinesRef.current.rotation.y += 0.0005 * speedMult;
      neuralLinesRef.current.rotation.x += 0.0003 * speedMult;
    }
    if (synapseRef.current) {
      synapseRef.current.rotation.y += 0.0005 * speedMult;
      synapseRef.current.rotation.x += 0.0003 * speedMult;
    }
  });

  return (
    <>
      {/* Brain mesh - the central realistic 3D human brain */}
      <mesh ref={brainRef} rotation={[0.2, 0.2, 0]}>
        <icosahedronGeometry args={[2, subdivisionLevel]} />
        <meshStandardMaterial color="#ffd1a8" roughness={0.4} metalness={0.05} />
      </mesh>

      {/* Neural connection points distributed in 3D space */}
      <points>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" args={[cloudPositions, 3]} />
        </bufferGeometry>
        <pointsMaterial
          color={NEURAL_COLOR}
          size={0.045}
          sizeAttenuation
          transparent
          opacity={0.55}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
        />
      </points>

      {/* Neural pathways between neighbouring points */}
      <lineSegments ref={neuralLinesRef}>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" args={[linePositions, 3]} />
        </bufferGeometry>
        <lineBasicMaterial
          color={NEURAL_COLOR}
          transparent
          opacity={0.14}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
        />
      </lineSegments>

      {/* Synapses between active cortical neurons */}
      <lineSegments ref={synapseRef}>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" args={[synapsePositions, 3]} />
        </bufferGeometry>
        <lineBasicMaterial
          color={NEURAL_COLOR}
          transparent
          opacity={0.2}
          depthWrite={false}
          blending={THREE.AdditiveBlending}
        />
      </lineSegments>

      {/* Active neurons - tinted and scaled by the pulses in useFrame */}
      {neuronSeeds.map((seed, index) => (
        <mesh
          key={index}
          position={seed.position}
          ref={(element) => {
            neuronRefs.current[index] = element;
          }}
        >
          <sphereGeometry args={[0.055, 8, 8]} />
          <meshBasicMaterial
            color={NEURAL_COLOR}
            transparent
            opacity={seed.baseOpacity}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      ))}

      {/* Market data ring - cyan while the market is open */}
      {marketOpen && (
        <mesh rotation={[0, 0.6, 0]}>
          <torusGeometry args={[2.35, 0.02, 8, 64]} />
          <meshBasicMaterial
            color={NEURAL_COLOR}
            transparent
            opacity={0.35}
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>
      )}

      {/* AI analysis shell - violet while the AI is active */}
      {aiActive && (
        <mesh rotation={[0.4, 0, 0.2]}>
          <icosahedronGeometry args={[2.55, 1]} />
          <meshBasicMaterial color={ANALYSIS_COLOR} wireframe transparent opacity={0.12} />
        </mesh>
      )}
    </>
  );
}

export function BrainAnimation({
  className,
  speed = 1,
  aiActive = true,
  reducedMotion = false,
  height = 420,
  interactive = true,
}: {
  className?: string;
  speed?: number;
  aiActive?: boolean;
  reducedMotion?: boolean;
  height?: number | string;
  interactive?: boolean;
}) {
  const { signals, isFyersConnected } = useAISignals();
  const { quotes } = useMarketQuotes(["NSE:NIFTY50-INDEX", "NSE:NIFTYBANK-INDEX"]);
  const { status: marketStatus } = useMarketStatus();

  // Device capability is only known in the browser, so it is resolved after
  // mount to keep the server-rendered markup stable.
  const [isMobile, setIsMobile] = useState(false);

  useEffect(() => {
    setIsMobile(
      /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(
        navigator.userAgent
      )
    );
  }, []);

  const particleCount = isMobile ? 300 : 600;
  const useReducedQuality = isMobile || reducedMotion;

  return (
    <div
      className={className}
      role="img"
      aria-label="3D brain showing live market data and AI signal activity"
      style={{
        width: "100%",
        height: typeof height === "number" ? `${height}px` : height,
        background: "transparent",
        borderRadius: "12px",
        overflow: "hidden",
        marginTop: 0,
        position: "relative",
        boxShadow: "none",
        pointerEvents: interactive ? "auto" : "none",
      }}
    >
      <Canvas
        camera={{ position: [0, 0, 8], fov: 60 }}
        dpr={[1, isMobile ? 1.5 : 2]}
        gl={{ antialias: !useReducedQuality, alpha: true }}
        style={{ width: "100%", height: "100%" }}
      >
        <ambientLight intensity={0.6} color="#ffffff" />
        <directionalLight position={[10, 10, 10]} intensity={0.8} color="#ffffff" />
        <directionalLight position={[-10, -10, -10]} intensity={0.5} color="#ffffff" />
        <OrbitControls
          enableDamping
          dampingFactor={0.05}
          enableZoom
          enablePan={false}
        />

        <BrainScene
          speed={speed}
          reducedMotion={reducedMotion}
          aiActive={aiActive}
          marketOpen={Boolean(marketStatus?.is_open)}
          particleCount={particleCount}
          useReducedQuality={useReducedQuality}
          signals={signals}
          quotes={quotes}
          isFyersConnected={isFyersConnected}
        />
      </Canvas>
    </div>
  );
}
