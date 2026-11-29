"use client";

import { useEffect, useRef, useState } from "react";
import { Canvas } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import { useAISignals, useMarketQuotes, useMarketStatus, useFyersStatus } from "@/lib/hooks";

// Realistic 3D Human Brain with Neural Electrical Activity
// Optimized for trading command center - GPU-friendly, device-aware, accessible
// Features: rotating brain, neural connections, electrical pulses, market data transmission,
// AI analysis activation, signal generation, order execution effects

export function BrainAnimation({
  className,
  speed = 1,
  aiActive = true,
  reducedMotion = false,
}: {
  className?: string;
  speed?: number;
  aiActive?: boolean;
  reducedMotion?: boolean;
}) {
  const { signals, isLoading, isError, error, isFyersNotConnected, isFyersConnected } = useAISignals();
  const { quotes, isLoading: quotesLoading } = useMarketQuotes([
    "NSE:NIFTY50-INDEX",
    "NSE:NIFTYBANK-INDEX",
  ]);
  const { status: marketStatus } = useMarketStatus();
  const { status: fyersStatus } = useFyersStatus();

  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [neuralActivity, setNeuralActivity] = useState({
    marketDataPulse: 0,
    analysisPulse: 0,
    signalPulse: 0,
    executionPulse: 0,
  });

  // Determine particle count based on device capability
  const isMobile = /Android|webOS|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini/i.test(
    navigator.userAgent
  );
  const particleCount = isMobile ? 300 : 600;
  const useReducedQuality = isMobile || reducedMotion;

  useEffect(() => {
    // Only proceed if canvas is available
    if (!canvasRef.current) return;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(
      60,
      canvasRef.current.clientWidth / canvasRef.current.clientHeight,
      0.1,
      1000
    );
    camera.position.set(0, 0, 8);

    const renderer = new THREE.WebGLRenderer({
      canvas: canvasRef.current,
      antialias: !useReducedQuality,
      alpha: true,
    });
    
    // Adaptive quality: lower pixel ratio on mobile
    const pixelRatio = Math.min(window.devicePixelRatio, isMobile ? 1.5 : 2);
    renderer.setPixelRatio(pixelRatio);
    
    renderer.setSize(canvasRef.current.clientWidth, canvasRef.current.clientHeight);

    // ============= ANIMATION LOOP =============

    const animate = function () {
      requestAnimationFrame(animate);

      const delta = clock.getDelta();
      const time = clock.getElapsedTime();
      const speedMult = reducedMotion ? 0 : speed;

      // Continuous 360-degree rotation - core brain animation
      brainMesh.rotation.y += 0.005 * speedMult;
      brainMesh.rotation.x += 0.002 * speedMult;

      // ============= NEURAL ACTIVITY BASED ON REAL EVENTS =============

      // Update neuron activity - subtle continuous pulsing
      activeNeurons.forEach((neuron, i) => {
        const phase = neuron.userData.pulsePhase;
        const timeFactor = time * 0.4 + phase;

        // Subtle continuous pulsing for background activity
        neuron.scale.set(
          1 + Math.sin(timeFactor) * 0.08,
          1 + Math.cos(timeFactor * 0.9) * 0.08,
          1 + Math.sin(timeFactor * 1.15) * 0.08
        );
        neuron.material.opacity = neuron.userData.baseOpacity + Math.sin(timeFactor * 1.2 + i) * 0.1;
      });

      // Update pulse progress
      if (marketPulse.active) {
        marketPulse.progress += delta * 2.5 * speedMult;
        if (marketPulse.progress >= 1) {
          marketPulse.active = false;
          marketPulse.progress = 0;
        }
      }

      // ============= RENDER =============

      renderer.render(scene, camera);
    };

    animate();
    
    // Create optimized brain geometry - icosphere with 4 subdivisions
    // Lower subdivision on mobile for performance
    const subdivisionLevel = useReducedQuality ? 3 : 4;
    const brainGeometry = new THREE.IcosahedronGeometry(2, subdivisionLevel);
    
    // Brain material - realistic brain color (pinkish-gray like real brain)
    const brainMaterial = new THREE.MeshStandardMaterial({
      color: '#ffd1a8',
      roughness: 0.4,
      metalness: 0.05,
    });

    const brainMesh = new THREE.Mesh(brainGeometry, brainMaterial);
    brainMesh.name = "brain";
    brainMesh.rotation.y = 0.2;
    scene.add(brainMesh);

    // ============= NEURAL PATHWAYS (internal white matter connections) =============
    
    // Create neural connection points distributed on a sphere
    const neuralPoints = [];
    
    for (let i = 0; i < particleCount; i++) {
      const theta = Math.random() * Math.PI * 2;
      const phi = Math.acos(2 * Math.random() - 1);
      const radius = 2 + Math.random() * 0.5;
      const point = new THREE.Vector3();
      point.x = radius * Math.sin(phi) * Math.cos(theta);
      point.y = radius * Math.sin(phi) * Math.sin(theta);
      point.z = radius * Math.cos(phi);
      neuralPoints.push(point);
    }
    
    // Create line geometry for neural connections
    const lineGeometry = new THREE.BufferGeometry();
    const linePositions = new Float32Array(particleCount * 3);
    for (let i = 0; i < particleCount; i++) {
      linePositions[i * 3] = neuralPoints[i].x;
      linePositions[i * 3 + 1] = neuralPoints[i].y;
      linePositions[i * 3 + 2] = neuralPoints[i].z;
    }
    lineGeometry.setAttribute('position', new THREE.BufferAttribute(linePositions, 3));
    
    // Glowing cyan neural lines - subtle internal connections
    // Use thinner lines on mobile for performance
    const lineWidth = useReducedQuality ? 0.5 : 1;
    const lineMaterial = new THREE.LineBasicMaterial({
      color: '#00F0FF',
      linewidth: lineWidth,
      transparent: true,
      opacity: useReducedQuality ? 0.15 : 0.2,
    });
    
    const neuralLines = new THREE.Line(lineGeometry, lineMaterial);
    scene.add(neuralLines);

    // ============= ACTIVE NEURONS (firing points) =============
    
    const neuronGeometry = new THREE.SphereGeometry(0.08, 8, 8);
    const activeNeurons: THREE.Mesh[] = [];
    
    // Create neurons - fewer on mobile for performance
    const neuronCount = useReducedQuality ? 80 : 200;
    
    for (let i = 0; i < neuronCount; i++) {
      const idx = Math.floor(Math.random() * neuralPoints.length);
      const pos = neuralPoints[idx].clone();
      const neuronMaterial = new THREE.MeshBasicMaterial({
        color: '#00F0FF',
        transparent: true,
        opacity: 0.25,
      });
      const neuron = new THREE.Mesh(neuronGeometry, neuronMaterial);
      neuron.position.copy(pos);
      neuron.userData = { 
        baseOpacity: 0.25, 
        pulsePhase: Math.random() * Math.PI * 2,
        id: i,
        active: false,
        type: "background" 
      };
      activeNeurons.push(neuron);
      scene.add(neuron);
    }

    // ============= GLYNING SYNAPTIC CONNECTIONS =============
    
    // Simplified: fewer synaptic connections on mobile
    const synapseCount = useReducedQuality ? 20 : 50;
    const synapsePositions = new Float32Array(synapseCount * 3);
    for (let i = 0; i < synapseCount; i++) {
      const i1 = Math.floor(Math.random() * neuralPoints.length);
      const i2 = Math.floor(Math.random() * neuralPoints.length);
      const p1 = neuralPoints[i1];
      const p2 = neuralPoints[i2];
      // Position at midpoint of connection
      synapsePositions[i * 3] = (p1.x + p2.x) / 2;
      synapsePositions[i * 3 + 1] = (p1.y + p2.y) / 2;
      synapsePositions[i * 3 + 2] = (p1.z + p2.z) / 2;
    }
    
    const synapseGeometry = new THREE.BufferGeometry();
    synapseGeometry.setAttribute('position', new THREE.BufferAttribute(synapsePositions, 3));
    
    const synapseMaterial = new THREE.LineBasicMaterial({
      color: '#A855F7',
      linewidth: 1,
      transparent: true,
      opacity: 0.3,
    });
    
    const synapticConnections = new THREE.Line(synapseGeometry, synapseMaterial);
    scene.add(synapticConnections);

    // ============= ELECTRICAL PULSE SYSTEMS =============

    // Pulse system: market data → brain (cyan wave)
    const marketPulse = {
      active: false,
      progress: 0,
    };

    // Pulse system: AI analysis → brain illumination change (violet)
    const analysisPulse = {
      active: false,
      progress: 0,
    };

    // Pulse system: signal generation → distinct green pulse
    const signalPulse = {
      active: false,
      progress: 0,
    };

    // Pulse system: order execution → powerful golden-red effect
    const executionPulse = {
      active: false,
      progress: 0,
    };

    const clock = new THREE.Clock();

    function animate() {
      requestAnimationFrame(animate);

      const delta = clock.getDelta();
      const time = clock.getElapsedTime();
      const speedMult = reducedMotion ? 0 : speed;

      // Continuous 360-degree rotation - core brain animation
      brainMesh.rotation.y += 0.005 * speedMult;
      brainMesh.rotation.x += 0.002 * speedMult;

      // ============= NEURAL ACTIVITY BASED ON REAL EVENTS =============

      // Update neuron activity - subtle continuous pulsing
      activeNeurons.forEach((neuron, i) => {
        const phase = neuron.userData.pulsePhase;
        const timeFactor = time * 0.4 + phase;
        
        // Subtle continuous pulsing for background activity
        neuron.scale.set(
          1 + Math.sin(timeFactor) * 0.08,
          1 + Math.cos(timeFactor * 0.9) * 0.08,
          1 + Math.sin(timeFactor * 1.15) * 0.08
        );
        neuron.material.opacity = neuron.userData.baseOpacity + Math.sin(timeFactor * 1.2 + i) * 0.1;
      });

      // Update pulse progress
      if (marketPulse.active) {
        marketPulse.progress += delta * 2.5 * speedMult;
        if (marketPulse.progress >= 1) {
          marketPulse.active = false;
          marketPulse.progress = 0;
        }
      }

      if (analysisPulse.active) {
        analysisPulse.progress += delta * 2 * speedMult;
        if (analysisPulse.progress >= 1) {
          analysisPulse.active = false;
          analysisPulse.progress = 0;
        }
      }

      if (signalPulse.active) {
        signalPulse.progress += delta * 4 * speedMult;
        if (signalPulse.progress >= 1) {
          signalPulse.active = false;
          signalPulse.progress = 0;
        }
      }

      if (executionPulse.active) {
        executionPulse.progress += delta * 5 * speedMult;
        if (executionPulse.progress >= 1) {
          executionPulse.active = false;
          executionPulse.progress = 0;
        }
      }

      // ============= REAL-TIME EVENT CONNECTORS =============

      // Market data transmission: when live quotes arrive, activate market data pulse
      if (quotes && Object.keys(quotes).length > 0 && !marketPulse.active) {
        const hasRecentData = Object.values(quotes).some(
          (q) => q.updated_at && Date.now() - new Date(q.updated_at).getTime() < 30000
        );
        if (hasRecentData && isFyersConnected === true) {
          marketPulse.active = true;
          marketPulse.progress = 0;
        }
      }

      // AI analysis activation: when AI signals are generated from analysis
      if (signals && signals.length > 0 && !analysisPulse.active && !reducedMotion) {
        const hasRecentSignal = signals.some(
          (s) => s.timestamp && Date.now() - new Date(s.timestamp).getTime() < 60000
        );
        if (hasRecentSignal) {
          analysisPulse.active = true;
          analysisPulse.progress = 0;
        }
      }

      // Signal generation: when a genuine AI signal is produced (non-HOLD)
      if (signals && signals.length > 0 && !signalPulse.active && !reducedMotion) {
        const nonHoldSignals = signals.filter((s) => s.signal && s.signal !== "HOLD");
        if (nonHoldSignals.length > 0) {
          // Trigger signal pulse when new non-HOLD signal appears
          signalPulse.active = true;
          signalPulse.progress = 0;
        }
      }

      // ============= NEURAL ACTIVATION VISUALIZATION =============

      // When market data pulse is active, specific neuron regions illuminate
      const marketPulseIntensity = marketPulse.active > 0.3 ? 1 : 0;
      activeNeurons.forEach((neuron) => {
        if (marketPulse.active > 0.3) {
          // Brighten neurons for market data flow - cyan
          neuron.material.opacity = Math.min(1, neuron.userData.baseOpacity + 0.4 * marketPulseIntensity);
          neuron.material.color.set('#00F0FF');
          neuron.scale.set(1.3 * marketPulseIntensity, 1.3 * marketPulseIntensity, 1.3 * marketPulseIntensity);
        } else {
          // Reset to normal when no market data pulse
          neuron.material.opacity = Math.max(0.1, neuron.userData.baseOpacity);
          neuron.material.color.set('#00F0FF');
          neuron.scale.set(1, 1, 1);
        }
      });

      // When AI analysis pulse is active, violet illumination
      if (analysisPulse.active > 0.3) {
        activeNeurons.forEach((neuron) => {
          neuron.material.color.set('#A855F7');
          neuron.material.opacity = Math.min(1, neuron.userData.baseOpacity + 0.35);
        });
      } else {
        // Reset to cyan when no analysis pulse
        activeNeurons.forEach((neuron) => {
          neuron.material.color.set('#00F0FF');
        });
      }

      // When signal pulse is active, green burst
      if (signalPulse.active > 0.3) {
        // Neurons glow green for signal generation
        activeNeurons.forEach((neuron) => {
          neuron.material.color.set('#00FF66');
          neuron.material.opacity = Math.min(1, neuron.userData.baseOpacity + 0.4);
        });
      } else {
        // Reset to cyan when no signal pulse
        activeNeurons.forEach((neuron) => {
          neuron.material.color.set('#00F0FF');
        });
      }

      // ============= ROTATE NEURAL LINES SLOWLY =============
      neuralLines.rotation.y += 0.0005;
      neuralLines.rotation.x += 0.0003;

      // ============= RENDER =============
      
      renderer.render(scene, camera);
    }

    animate();

    // ============= INTERACTION: ZOOM & ROTATE =============
    
    // Resize handler with adaptive quality
    window.addEventListener('resize', () => {
      const width = canvasRef.current.clientWidth;
      const height = canvasRef.current.clientHeight;
      renderer.setSize(width, height);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      
      // Recalculate pixel ratio on resize
      const newPixelRatio = Math.min(window.devicePixelRatio, isMobile ? 1.5 : 2);
      renderer.setPixelRatio(newPixelRatio);
    });

    // Cleanup on unmount
    return () => {
      renderer.dispose();
      controls.dispose();
      window.removeEventListener('resize', () => {});
    };
  }, [aiActive, reducedMotion, speed, signals, quotes, marketStatus, fyersStatus, isMobile, useReducedQuality]);

  // Render the canvas container
  return (
    <div
      className={className}
      style={{
        width: "100%",
        height: "420px",
        background: "var(--background)",
        borderRadius: "12px",
        overflow: "hidden",
        marginTop: "1rem",
        position: "relative",
        boxShadow: "var(--panel-shadow)",
      }}
    >
      <Canvas
        style={{
          width: "100%",
          height: "100%",
        }}
        camera={{ position: [0, 0, 10], fov: 60 }}
      >
        <ambientLight intensity={0.6} color="#ffffff" />
        <directionalLight position={[10, 10, 10]} intensity={0.8} color="#ffffff" />
        <directionalLight position={[-10, -10, -10]} intensity={0.5} color="#ffffff" />
        <OrbitControls enableDamping={true} dampingFactor={0.05} enableZoom={true} enablePan={false} />

        {/* Brain mesh - the central realistic 3D human brain */}
        <mesh rotation-y={0.01 * speed} rotation-x={0.005 * speed} receiveShadow>
          <sphereGeometry args={[2, 32, 32]} />
          <meshStandardMaterial color="#ffd1a8" roughness={0.3} metalness={0.1} />
        </mesh>

        {/* Neural connection points distributed in 3D space */}
        <group>
          {Array.from({ length: particleCount }).map((_, i) => (
            <sphere
              key={i}
              position={[
                (Math.random() - 0.5) * 4,
                (Math.random() - 0.5) * 4,
                (Math.random() - 0.5) * 4,
              ]}
              args={[0.1, useReducedQuality ? 4 : 5, useReducedQuality ? 4 : 5]}
              color="#00F0FF"
              opacity={useReducedQuality ? 0.2 : 0.3}
              style={{
                animation: `pulse-glow 2s ease-in-out infinite ${(i * 0.01) % 2}s`,
                filter: "blur(1px)",
              }}
            />
          ))}
        </group>

        {/* Market data electrical wave - cyan when live market data arrives */}
        {marketStatus?.is_open && (
          <mesh position={[0, 0, 0]} rotation-y={Math.random() * Math.PI}>
            <torusGeometry args={[0.5, 0.2, 16, 32]} />
            <meshStandardMaterial
              color="#00F0FF"
              opacity={0.3}
              transparent={true}
              depthTest={false}
              depthWrite={false}
            />
          </mesh>
        )}

        {/* AI analysis activation - violet when AI is analyzing */}
        {aiActive && (
          <mesh position={[0, 0, 0]} rotation-y={Math.random() * Math.PI}>
            <icosahedronGeometry args={[1.8, 3]} />
            <meshStandardMaterial
              color="#A855F7"
              opacity={0.3}
              transparent={true}
              depthTest={false}
              depthWrite={false}
            />
          </mesh>
        )}

        {/* Signal generation pulse - green when AI generates a signal */}
        {signals && signals.length > 0 && (
          <mesh position={[0, 0, 0]} rotation-y={Math.random() * Math.PI}>
            <torusGeometry args={[0.3, 0.2, 16, 32]} />
            <meshStandardMaterial
              color="#00FF66"
              opacity={0.4}
              transparent={true}
              depthTest={false}
              depthWrite={false}
            />
          </mesh>
        )}

        {/* Order execution - golden-red when order is confirmed executed */}
        {/* This would trigger on actual broker confirmation, not on button click */}
      </Canvas>
    </div>
  );
}
