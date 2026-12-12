import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { RotateCcw, ZoomIn, ZoomOut } from 'lucide-react'
import type { Latest, SettingsData } from '../types'
import { humidityCondition, soilCondition, temperatureCondition } from '../environment'

type Target = { key: string; title: string; detail: string }
type Props = { latest: Latest | null; settings: SettingsData | null; className?: string }
const resolveStatusColor = (value: string) => {
  const token = /^var\((--[^)]+)\)$/.exec(value)?.[1]
  return token ? getComputedStyle(document.documentElement).getPropertyValue(token).trim() || '#6B7280' : value
}
const TARGETS: Record<string, Target> = {
  tray: { key: 'tray', title: 'Seedling trays', detail: 'Black modular trays arranged on the nursery bench. Batch records are managed in Crop Management.' },
  area: { key: 'area', title: 'Monitoring area', detail: 'Environmental readings are associated with this monitoring area. Match the batch area in its crop record.' },
  roof: { key: 'roof', title: 'Clear plastic roof', detail: 'A light timber rim supports a clear roof sheet, matching the covered top of the physical prototype.' },
  temperature: { key: 'temperature', title: 'Temperature and humidity sensor', detail: 'Measures the air around the seedlings.' },
  soil: { key: 'soil', title: 'Soil condition sensor', detail: 'Shows the backend-derived moisture percentage and soil classification.' },
  esp32: { key: 'esp32', title: 'Nursery monitoring device', detail: 'Sends sensor readings to the nursery dashboard.' },
}

type SceneBundle = {
  renderer: THREE.WebGLRenderer; camera: THREE.PerspectiveCamera; controls: OrbitControls
  clickable: THREE.Object3D[]; tempGlow: THREE.Mesh; soilLed: THREE.Mesh; espLed: THREE.Mesh
  soilSurface: THREE.MeshStandardMaterial; foliage: THREE.MeshStandardMaterial; puddles: THREE.Group; mist: THREE.Points; frost: THREE.Points
  heat: THREE.Group; plants: THREE.Group[]; world: THREE.Scene; wilt: { amount: number }
}

export default function NurseryScene({ latest, settings, className = '' }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const scene = useRef<SceneBundle | null>(null)
  const [selected, setSelected] = useState<Target | null>(null)
  const reading = latest?.is_live ? latest.reading : null
  const temperature = reading?.temperature ?? null
  const tempTone = temperatureCondition(temperature, Boolean(latest?.is_live), settings)
  const soilTone = soilCondition(reading?.soil_moisture_percent ?? null, reading?.soil_state, Boolean(latest?.is_live))
  const humidityTone = humidityCondition(reading?.humidity ?? null, Boolean(latest?.is_live), settings)

  useEffect(() => {
    const node = host.current
    if (!node) return
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false, powerPreference: 'low-power' })
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.65))
    renderer.setSize(node.clientWidth, node.clientHeight)
    renderer.shadowMap.enabled = true
    renderer.shadowMap.type = THREE.PCFSoftShadowMap
    renderer.outputColorSpace = THREE.SRGBColorSpace
    renderer.toneMapping = THREE.ACESFilmicToneMapping
    renderer.toneMappingExposure = 1.15
    renderer.domElement.setAttribute('aria-label', 'Interactive 3D nursery model. Drag to rotate, scroll or pinch to zoom, and select equipment for details. Use the component list for keyboard access to each item.')
    node.appendChild(renderer.domElement)

    const world = new THREE.Scene()
    world.background = new THREE.Color('#F7F7F2')
    const camera = new THREE.PerspectiveCamera(38, node.clientWidth / node.clientHeight, 0.1, 100)
    camera.position.set(10.2, 8.5, 11.2)
    const controls = new OrbitControls(camera, renderer.domElement)
    controls.target.set(0, 1.35, 0)
    controls.enableDamping = true
    controls.dampingFactor = 0.055
    controls.minDistance = 7
    controls.maxDistance = 24
    controls.maxPolarAngle = Math.PI * 0.48
    controls.update()

    world.add(new THREE.HemisphereLight('#f8fff7', '#758374', 2.05))
    const sun = new THREE.DirectionalLight('#fff7e8', 3.1)
    sun.position.set(-6, 12, 7)
    sun.castShadow = true
    sun.shadow.mapSize.set(1024, 1024)
    world.add(sun)
    const fill = new THREE.DirectionalLight('#c5d8ce', 1.15)
    fill.position.set(7, 5, -7)
    world.add(fill)

    const clickable: THREE.Object3D[] = []
    const plantGroups: THREE.Group[] = []
    const wilt = { amount: 0 }
    const tempGlowMat = new THREE.MeshStandardMaterial({ color: '#87938a', emissive: '#87938a', emissiveIntensity: 0.35, roughness: 0.35 })
    const soilLedMat = new THREE.MeshStandardMaterial({ color: '#89928b', emissive: '#89928b', emissiveIntensity: 0.55 })
    const geometry = (w: number, h: number, d: number) => new THREE.BoxGeometry(w, h, d)
    const addBox = (parent: THREE.Object3D, dimensions: [number, number, number], position: [number, number, number], material: THREE.Material, target?: string, cast = true) => {
      const mesh = new THREE.Mesh(geometry(...dimensions), material)
      mesh.position.set(...position)
      mesh.castShadow = cast
      mesh.receiveShadow = true
      if (target) { mesh.userData.target = target; clickable.push(mesh) }
      parent.add(mesh)
      return mesh
    }
    const addCylinder = (parent: THREE.Object3D, radius: number, height: number, position: [number, number, number], material: THREE.Material, target?: string) => {
      const mesh = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, height, 16), material)
      mesh.position.set(...position); mesh.castShadow = true
      if (target) { mesh.userData.target = target; clickable.push(mesh) }
      parent.add(mesh)
      return mesh
    }
    const frameMat = new THREE.MeshPhysicalMaterial({ color: '#B88B5A', roughness: 0.82, metalness: 0.02 })
    const cardboardMat = new THREE.MeshStandardMaterial({ color: '#E7E4DB', roughness: 0.96 })
    const glassMat = new THREE.MeshPhysicalMaterial({ color: '#D9E7E7', transparent: true, opacity: 0.22, roughness: 0.22, metalness: 0.01, side: THREE.DoubleSide, depthWrite: false })
    const roofMat = new THREE.MeshPhysicalMaterial({ color: '#DCE9E5', transparent: true, opacity: 0.38, roughness: 0.28, metalness: 0.01, side: THREE.DoubleSide, depthWrite: false })
    const floorMat = new THREE.MeshStandardMaterial({ color: '#47784C', roughness: 0.98 })
    const structure = new THREE.Group()
    world.add(structure)
    addBox(structure, [8.5, 0.18, 5.3], [0, 0.04, 0], floorMat, 'area')
    // Cardboard plinth and light wooden frame follow the handmade box prototype.
    addBox(structure, [8.34, 0.16, 5.14], [0, -0.055, 0], frameMat)
    for (const z of [-2.55, 2.55]) addBox(structure, [8.16, 0.54, 0.08], [0, 0.36, z], cardboardMat)
    for (const x of [-4.08, 4.08]) addBox(structure, [0.08, 0.54, 4.98], [x, 0.36, 0], cardboardMat)

    const postXs = [-4.05, -1.35, 1.35, 4.05]
    const postZs = [-2.48, 2.48]
    for (const x of postXs) for (const z of postZs) {
      addBox(structure, [0.105, 2.52, 0.105], [x, 1.42, z], frameMat)
    }
    for (const z of postZs) {
      addBox(structure, [8.18, 0.1, 0.11], [0, 2.66, z], frameMat)
      addBox(structure, [8.18, 0.08, 0.1], [0, 0.69, z], frameMat)
      addBox(structure, [8.0, 1.72, 0.025], [0, 1.64, z], glassMat)
      for (const x of [-2.7, 0, 2.7]) {
        addBox(structure, [0.075, 1.7, 0.065], [x, 1.64, z], frameMat)
      }
    }
    for (const x of [-4.05, 4.05]) {
      addBox(structure, [0.11, 0.1, 4.9], [x, 2.66, 0], frameMat)
      addBox(structure, [0.1, 0.08, 4.8], [x, 0.69, 0], frameMat)
      addBox(structure, [0.025, 1.72, 4.76], [x, 1.64, 0], glassMat)
      addBox(structure, [0.07, 1.7, 0.07], [x, 1.64, 0], frameMat)
    }
    // A white front fascia and clear window echo the prototype's broad front trim.
    addBox(structure, [4.8, 0.34, 0.09], [0, 2.28, 2.55], cardboardMat, 'area')
    addBox(structure, [0.1, 0.28, 0.1], [0, 2.28, 2.62], frameMat)

    // Flat timber-rimmed clear-plastic roof, visible from the default camera angle.
    addBox(structure, [8.12, 0.045, 4.82], [0, 2.75, 0], roofMat, undefined, false)
    for (const x of [-4.08, 4.08]) addBox(structure, [0.11, 0.11, 4.92], [x, 2.73, 0], frameMat, 'roof')
    for (const z of [-2.52, 2.52]) addBox(structure, [8.2, 0.11, 0.11], [0, 2.73, z], frameMat, 'roof')
    for (const x of [-2.7, 0, 2.7]) addBox(structure, [0.075, 0.055, 4.78], [x, 2.72, 0], frameMat, 'roof')

    // Short grass tufts give the floor the artificial-turf texture in the photos.
    const grassGeometry = new THREE.ConeGeometry(0.026, 0.13, 3)
    const grassMaterial = new THREE.MeshStandardMaterial({ color: '#6F985A', roughness: 0.95 })
    const grass = new THREE.InstancedMesh(grassGeometry, grassMaterial, 260)
    const grassDummy = new THREE.Object3D()
    let grassCount = 0
    for (let i = 0; i < 260; i++) {
      const x = -4.05 + ((i * 37) % 101) / 101 * 8.1
      const z = -2.35 + ((i * 53) % 97) / 97 * 4.7
      if (Math.abs(x) < 2.25 && Math.abs(z) < 0.95) continue
      grassDummy.position.set(x, 0.2, z)
      grassDummy.rotation.y = (i % 9) * 0.7
      grassDummy.scale.set(0.8 + (i % 3) * 0.12, 0.65 + (i % 4) * 0.15, 0.8 + (i % 2) * 0.1)
      grassDummy.updateMatrix()
      grass.setMatrixAt(grassCount++, grassDummy.matrix)
    }
    grass.count = grassCount
    grass.instanceMatrix.needsUpdate = true
    structure.add(grass)

    // Black modular seed tray sits directly on the prototype's turf floor.
    const blackMat = new THREE.MeshStandardMaterial({ color: '#20251f', roughness: 0.88 })
    const tray = new THREE.Group(); tray.position.set(-0.15, 0.17, 0.05); structure.add(tray)
    addBox(tray, [4.42, 0.16, 1.78], [0, 0.07, 0], blackMat, 'tray')
    addBox(tray, [4.15, 0.06, 1.57], [0, 0.12, 0], new THREE.MeshStandardMaterial({ color: '#30352F', roughness: 0.92 }), 'tray')
    const cellMat = new THREE.MeshStandardMaterial({ color: '#323a31', roughness: 0.92 })
    const soilMat = new THREE.MeshStandardMaterial({ color: '#554a38', roughness: 1 })
    const sproutMat = new THREE.MeshStandardMaterial({ color: '#89a773', roughness: 0.8 })
    const stemMat = new THREE.MeshStandardMaterial({ color: '#789867', roughness: 0.86 })
    const cellGeo = new THREE.CylinderGeometry(0.105, 0.13, 0.13, 8)
    for (let row = 0; row < 4; row++) for (let col = 0; col < 8; col++) {
      const x = -1.78 + col * 0.51, z = -0.56 + row * 0.37
      const cell = new THREE.Mesh(cellGeo, cellMat); cell.position.set(x, 0.18, z); cell.castShadow = true; cell.userData.target = 'tray'; clickable.push(cell); tray.add(cell)
      const soil = new THREE.Mesh(new THREE.CylinderGeometry(0.084, 0.1, 0.045, 8), soilMat); soil.position.set(x, 0.267, z); soil.userData.target = 'tray'; clickable.push(soil); tray.add(soil)
      const plant = new THREE.Group(); plant.position.set(x, 0.29, z); plant.userData.baseTilt = (row + col) % 2 ? -0.025 : 0.025; tray.add(plant); plantGroups.push(plant)
      const stem = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.018, 0.17, 6), stemMat); stem.position.y = 0.09; stem.userData.target = 'tray'; clickable.push(stem); plant.add(stem)
      for (const side of [-1, 1]) {
        const leaf = new THREE.Mesh(new THREE.SphereGeometry(0.07, 8, 6), sproutMat)
        leaf.scale.set(0.78, 0.26, 0.43); leaf.position.set(side * 0.055, 0.12, 0); leaf.rotation.z = side * -0.48; leaf.userData.target = 'tray'; clickable.push(leaf); plant.add(leaf)
      }
    }

    // Small puddle patches, humidity mist and frost particles are hidden until their live sensor thresholds are reached.
    const puddles = new THREE.Group(); tray.add(puddles)
    const waterMat = new THREE.MeshPhysicalMaterial({ color: '#6F91A5', transparent: true, opacity: 0.62, roughness: 0.12, metalness: 0.06, side: THREE.DoubleSide, depthWrite: false })
    for (const [x, z, radius] of [[-1.8, -0.78, 0.2], [-0.9, 0.78, 0.22], [0.75, -0.78, 0.18], [1.65, 0.78, 0.2]] as number[][]) {
      const puddle = new THREE.Mesh(new THREE.CircleGeometry(radius, 20), waterMat)
      puddle.rotation.x = -Math.PI / 2; puddle.position.set(x, 0.31, z); puddles.add(puddle)
    }
    puddles.visible = false
    const makeParticles = (count: number, color: string, size: number, opacity: number, yLow: number, yHigh: number) => {
      const positions = new Float32Array(count * 3)
      for (let i = 0; i < count; i++) {
        positions[i * 3] = Math.sin(i * 12.37) * 1.95
        positions[i * 3 + 1] = yLow + ((i * 17) % count) / count * (yHigh - yLow)
        positions[i * 3 + 2] = Math.cos(i * 7.91) * 0.82
      }
      const particleGeometry = new THREE.BufferGeometry(); particleGeometry.setAttribute('position', new THREE.BufferAttribute(positions, 3))
      const particleMaterial = new THREE.PointsMaterial({ color, size, transparent: true, opacity, depthWrite: false, sizeAttenuation: true })
      return new THREE.Points(particleGeometry, particleMaterial)
    }
    const mist = makeParticles(28, '#FFFFFF', 0.12, 0.4, 0.75, 1.75); structure.add(mist); mist.visible = false
    const frost = makeParticles(32, '#EAF4F7', 0.085, 0.88, 0.45, 1.5); structure.add(frost); frost.visible = false
    const heat = new THREE.Group(); structure.add(heat); heat.visible = false
    const heatMaterial = new THREE.MeshBasicMaterial({ color: '#C87955', transparent: true, opacity: 0.22, side: THREE.DoubleSide, depthWrite: false })
    for (let i = 0; i < 3; i++) {
      const ring = new THREE.Mesh(new THREE.TorusGeometry(0.7 + i * 0.22, 0.018, 5, 42), heatMaterial)
      ring.position.set(0, 0.82 + i * 0.32, 0); ring.rotation.x = Math.PI / 2; heat.add(ring)
    }

    // Electronics enclosure and cable paths (visual reference only).
    const electronics = new THREE.Group(); electronics.position.set(3.12, 0.98, 1.48); structure.add(electronics)
    addBox(electronics, [0.78, 0.58, 0.42], [0, 0, 0], new THREE.MeshStandardMaterial({ color: '#d5d8cd', roughness: 0.7 }), 'esp32')
    addBox(electronics, [0.5, 0.04, 0.23], [0, 0.305, 0], new THREE.MeshStandardMaterial({ color: '#285b42', roughness: 0.8 }), 'esp32')
    const espLed = new THREE.Mesh(new THREE.SphereGeometry(0.052, 12, 8), new THREE.MeshStandardMaterial({ color: '#92a098', emissive: '#92a098', emissiveIntensity: 0.5 }))
    espLed.position.set(-0.21, 0.34, 0); electronics.add(espLed)
    addCylinder(electronics, 0.02, 0.65, [0.29, 0.52, 0], frameMat, 'esp32')

    // Small labeled sensor nodes with glowing state indicators.
    const dht = new THREE.Group(); dht.position.set(-1.55, 1.72, -1.65); structure.add(dht)
    addBox(dht, [0.19, 0.31, 0.12], [0, 0, 0], new THREE.MeshStandardMaterial({ color: '#eff1e9', roughness: 0.5 }), 'temperature')
    const tempLed = new THREE.Mesh(new THREE.SphereGeometry(0.092, 16, 10), tempGlowMat); tempLed.position.set(0, 0.22, 0); tempLed.userData.target = 'temperature'; clickable.push(tempLed); dht.add(tempLed)
    const probe = new THREE.Group(); probe.position.set(0.65, 0.85, 0.53); structure.add(probe)
    addBox(probe, [0.13, 0.3, 0.12], [0, 0.38, 0], new THREE.MeshStandardMaterial({ color: '#d9dfd1', roughness: 0.7 }), 'soil')
    addCylinder(probe, 0.025, 0.56, [0, 0, 0], new THREE.MeshStandardMaterial({ color: '#89917f', metalness: 0.5, roughness: 0.4 }), 'soil')
    const moistureLed = new THREE.Mesh(new THREE.SphereGeometry(0.082, 14, 8), soilLedMat); moistureLed.position.set(0, 0.6, 0.08); moistureLed.userData.target = 'soil'; clickable.push(moistureLed); probe.add(moistureLed)

    // Subtle sensor wiring along the bench, without asserting any other GPIO.
    const wireMat = new THREE.MeshStandardMaterial({ color: '#34473b', roughness: 0.7 })
    const wirePoints = [new THREE.Vector3(3.1, 1.08, 1.45), new THREE.Vector3(2.2, 1.1, 1.2), new THREE.Vector3(0.7, 1.3, 0.55), new THREE.Vector3(-1.5, 1.9, -1.5)]
    const wire = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(wirePoints), 32, 0.018, 5, false), wireMat)
    structure.add(wire)

    // Nursery footprint marker makes the monitoring region selectable.
    const areaRing = new THREE.Mesh(new THREE.RingGeometry(2.7, 2.78, 64), new THREE.MeshBasicMaterial({ color: '#A8BFA5', transparent: true, opacity: 0.45, side: THREE.DoubleSide }))
    areaRing.rotation.x = -Math.PI / 2; areaRing.position.y = 0.15; areaRing.position.z = -0.8; areaRing.userData.target = 'area'; clickable.push(areaRing); structure.add(areaRing)
    const shadow = new THREE.Mesh(new THREE.PlaneGeometry(200, 200), new THREE.ShadowMaterial({ opacity: 0.09 }))
    shadow.rotation.x = -Math.PI / 2; shadow.position.y = -0.065; shadow.receiveShadow = true; world.add(shadow)
    const grid = new THREE.GridHelper(32, 32, '#d7dfd5', '#e5eae3'); grid.position.y = -0.06; (grid.material as THREE.Material).transparent = true; (grid.material as THREE.Material).opacity = 0.4; world.add(grid)

    const onResize = () => {
      if (!node.clientWidth || !node.clientHeight) return
      camera.aspect = node.clientWidth / node.clientHeight; camera.updateProjectionMatrix(); renderer.setSize(node.clientWidth, node.clientHeight)
    }
    const resizeObserver = new ResizeObserver(onResize); resizeObserver.observe(node)
    const raycaster = new THREE.Raycaster(), pointer = new THREE.Vector2()
    let down: [number, number] | null = null
    const pointerDown = (event: PointerEvent) => { down = [event.clientX, event.clientY] }
    const pointerUp = (event: PointerEvent) => {
      if (!down || Math.hypot(event.clientX - down[0], event.clientY - down[1]) > 7) { down = null; return }
      const rect = renderer.domElement.getBoundingClientRect()
      pointer.set(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1)
      raycaster.setFromCamera(pointer, camera)
      const hit = raycaster.intersectObjects(clickable, false).find(item => item.object.userData.target)
      if (hit) setSelected(TARGETS[hit.object.userData.target] || null)
      down = null
    }
    renderer.domElement.addEventListener('pointerdown', pointerDown)
    renderer.domElement.addEventListener('pointerup', pointerUp)
    let frame = 0
    const clock = new THREE.Clock()
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    scene.current = { renderer, camera, controls, clickable, tempGlow: tempLed, soilLed: moistureLed, espLed, soilSurface: soilMat, foliage: sproutMat, puddles, mist, frost, heat, plants: plantGroups, world, wilt }
    const animate = () => {
      frame = requestAnimationFrame(animate); controls.update()
      if (!reducedMotion) {
        const time = clock.getElapsedTime()
        plantGroups.forEach((plant, index) => { plant.rotation.z = (plant.userData.baseTilt || 0) + Math.sin(time * 0.8 + index * 0.7) * 0.025 + (index % 2 ? 1 : -1) * wilt.amount * 0.34 })
        heat.rotation.y = Math.sin(time * 0.42) * 0.07
        const cloudPositions = mist.geometry.attributes.position as THREE.BufferAttribute
        for (let i = 0; i < cloudPositions.count; i++) cloudPositions.setY(i, 0.75 + ((time * 0.08 + i / cloudPositions.count) % 1) * 0.95)
        cloudPositions.needsUpdate = true
      }
      renderer.render(world, camera)
    }
    animate()
    return () => {
      cancelAnimationFrame(frame); resizeObserver.disconnect()
      renderer.domElement.removeEventListener('pointerdown', pointerDown); renderer.domElement.removeEventListener('pointerup', pointerUp)
      controls.dispose(); renderer.dispose()
      world.traverse(object => { if (object instanceof THREE.Mesh || object instanceof THREE.Points) { object.geometry.dispose(); const materials = Array.isArray(object.material) ? object.material : [object.material]; materials.forEach(material => material.dispose()) } })
      node.removeChild(renderer.domElement); scene.current = null
    }
  }, [])

  useEffect(() => {
    const current = scene.current
    if (!current) return
    const color = new THREE.Color(resolveStatusColor(tempTone.color))
    const tempMaterial = current.tempGlow.material as THREE.MeshStandardMaterial
    tempMaterial.color.copy(color); tempMaterial.emissive.copy(color)
    const soilMaterial = current.soilLed.material as THREE.MeshStandardMaterial
    soilMaterial.color.set(resolveStatusColor(soilTone.color)); soilMaterial.emissive.set(resolveStatusColor(soilTone.color))
    const connected = Boolean(latest?.device_online ?? latest?.is_live)
    const led = current.espLed.material as THREE.MeshStandardMaterial
    const ledColor = resolveStatusColor(connected ? 'var(--status-normal)' : 'var(--status-neutral)')
    led.color.set(ledColor); led.emissive.set(ledColor)

    const coldCritical = Boolean(latest?.is_live && temperature !== null && tempTone.tone === 'critical-cold')
    const hot = latest?.is_live && (tempTone.tone === 'warm' || tempTone.tone === 'hot')
    const soilDry = latest?.is_live && (soilTone.tone === 'dry' || soilTone.tone === 'very-dry')
    const soilWet = latest?.is_live && (soilTone.tone === 'wet' || soilTone.tone === 'very-wet')
    const humid = latest?.is_live && humidityTone.tone === 'very-humid'
    current.frost.visible = coldCritical
    current.heat.visible = Boolean(hot)
    current.mist.visible = Boolean(humid)
    current.puddles.visible = Boolean(soilWet)
    current.world.background = new THREE.Color(coldCritical ? '#EAF1F5' : hot ? '#FAF2DE' : '#F7F7F2')
    current.soilSurface.color.set(soilDry ? '#766044' : soilWet ? '#393f38' : '#554a38')
    current.foliage.color.set(soilDry || tempTone.tone === 'hot' ? '#A58C58' : coldCritical ? '#78929A' : '#89a773')
    current.wilt.amount = tempTone.tone === 'hot' ? 0.85 : soilTone.tone === 'very-dry' ? 0.8 : hot || soilDry ? 0.38 : 0
  }, [tempTone.tone, tempTone.color, soilTone.tone, soilTone.color, humidityTone.tone, latest?.is_live, latest?.device_online, settings?.temperature_critical_min, temperature])

  const reset = () => { const current = scene.current; if (!current) return; current.camera.position.set(10.2, 8.5, 11.2); current.controls.target.set(0, 1.35, 0); current.controls.update() }
  const zoom = (factor: number) => { const current = scene.current; if (!current) return; const offset = current.camera.position.clone().sub(current.controls.target).multiplyScalar(factor); current.camera.position.copy(current.controls.target.clone().add(offset)); current.controls.update() }
  const deviceOnline = Boolean(latest?.device_online ?? latest?.is_live)

  return <div className={`nursery-view ${className}`}>
    <div className="scene-wrap"><div className="scene-canvas" ref={host} />
      <div className="scene-chip"><i className={deviceOnline ? 'is-online' : ''} />{deviceOnline ? (latest?.is_live ? 'Connected · current readings' : 'Connected · reading out of date') : latest?.status === 'missing' ? 'Waiting for first reading' : 'Device disconnected'}</div>
      <div className="scene-controls"><button aria-label="Zoom in" onClick={() => zoom(0.84)}><ZoomIn size={17} /></button><button aria-label="Zoom out" onClick={() => zoom(1.2)}><ZoomOut size={17} /></button><button aria-label="Reset camera" onClick={reset}><RotateCcw size={15} /></button></div>
      <div className="scene-hint">Drag to rotate <b>·</b> scroll to zoom <b>·</b> select a component or use the component list</div>
    </div>
    <aside className="scene-info">
      <div className="scene-info-head"><span className="small-cap">NURSERY MODEL</span><strong>Monitoring area</strong><p>Compact framed enclosure with translucent panels and a modular seedling bench.</p></div>
      <details className="scene-component-picker">
        <summary>Browse model components</summary>
        <div className="scene-component-options">
          {Object.values(TARGETS).map(target => <button key={target.key} type="button" aria-pressed={selected?.key === target.key} onClick={() => setSelected(target)}>{target.title}</button>)}
        </div>
      </details>
      <div className="scene-readings">
        <div className="scene-reading"><span className="reading-dot" style={{ background: tempTone.color }} /><div><small>Temperature</small><strong>{reading?.temperature == null ? '—' : `${reading.temperature.toFixed(1)} °C`}</strong></div></div>
        <div className="scene-reading"><span className="reading-dot" style={{ background: humidityTone.color }} /><div><small>Relative humidity</small><strong>{reading?.humidity == null ? '—' : `${reading.humidity.toFixed(1)}%`}</strong></div></div>
        <div className="scene-reading"><span className="reading-dot" style={{ background: soilTone.color }} /><div><small>Soil moisture</small><strong>{soilTone.label}</strong></div></div>
      </div>
      <div className="scene-condition"><span className="small-cap">TEMPERATURE VISUAL STATE</span><div><i style={{ background: tempTone.color }} />{tempTone.label}</div><p>Heat shimmer follows live warning bands. Frost appears only at or below the configured critical low temperature; soil wetness does not trigger frost.</p></div>
      <div className="scene-condition"><span className="small-cap">HUMIDITY STATE</span><div><i style={{ background: humidityTone.color }} />{humidityTone.label}</div><p>Mist appears when live humidity is above its configured warning maximum.</p></div>
      <div className="scene-condition"><span className="small-cap">SOIL CONDITION</span><div><i style={{ background: soilTone.color }} />{soilTone.label}</div><p>Percentage and classification come from FastAPI using the fixed calibration references.</p></div>
      <div className="scene-condition"><span className="small-cap">MONITORING AREA</span><div><i style={{ background: latest?.is_live ? '#548765' : '#89928b' }} />{settings?.monitoring_area || 'Main Nursery'} · {latest?.is_live ? 'Fresh readings' : latest?.available ? 'Stale reading' : 'Awaiting readings'}</div><p>Readings are assigned to this configured device area.</p></div>
      {selected && <div className="scene-selected"><button onClick={() => setSelected(null)} aria-label="Close selection">×</button><span className="small-cap">SELECTED COMPONENT</span><strong>{selected.title}</strong><p>{selected.detail}</p></div>}
      <div className="scene-status"><span>Device</span><b className={deviceOnline ? 'text-green' : 'text-muted'}>{deviceOnline ? 'Connected' : 'Not connected'}</b></div>
    </aside>
  </div>
}
