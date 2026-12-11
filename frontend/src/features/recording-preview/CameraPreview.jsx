import React, { useEffect, useRef, useState } from 'react';
import { cameraProjection } from './cameraProjection.js';
import { sceneReference, REFERENCE_ASSETS } from './sceneReferences.js';
import { previewViewport, REFERENCE_WIDTH } from './previewViewport.js';

export default function CameraPreview({ recording, viewportScale, xray = false }) {
  const canvas = useRef(null);
  const renderer = useRef(null);
  const current = useRef(null);
  const projection = cameraProjection(recording);
  const viewport = previewViewport(recording);
  projection.aspect = viewport.sourceAspect;
  current.current = projection;
  const [state, setState] = useState('loading');
  const [attempt, setAttempt] = useState(0);
  const [backgrounds, setBackgrounds] = useState({});
  useEffect(() => {
    let cancelled = false;
    setState('loading');
    const element = canvas.current;
    const lost = event => { event.preventDefault(); setState('lost'); };
    const restored = () => setAttempt(value => value + 1);
    element.addEventListener('webglcontextlost', lost);
    element.addEventListener('webglcontextrestored', restored);
    import('./cameraRenderer.js').then(({ createCameraRenderer }) => {
      if (cancelled) return;
      renderer.current = createCameraRenderer(element,
        () => { if (!cancelled) setState('ready'); },
        () => { if (!cancelled) setState('failed'); });
      renderer.current.update(current.current);
      renderer.current.resize();
    }).catch(() => { if (!cancelled) setState('failed'); });
    const resize = () => renderer.current?.resize();
    window.addEventListener('resize', resize);
    return () => {
      cancelled = true;
      window.removeEventListener('resize', resize);
      element.removeEventListener('webglcontextlost', lost);
      element.removeEventListener('webglcontextrestored', restored);
      renderer.current?.dispose();
      renderer.current = null;
    };
  }, [attempt]);
  useEffect(() => { renderer.current?.update(projection); }, [projection.fov, projection.projectedViewmodel, projection.thirdPerson, projection.aspect]);
  useEffect(() => { renderer.current?.resize(); }, [viewportScale, viewport.sourceAspect, viewport.displayAspect]);
  const mode = projection.thirdPerson ? 'shoulder' : 'world';
  const reference = sceneReference(recording, projection.thirdPerson);
  const backgroundError = backgrounds[reference.background] === 'failed';
  const loading = !backgrounds[reference.background] || (!projection.thirdPerson && state === 'loading');
  const failed = backgroundError || (!projection.thirdPerson && ['failed', 'lost'].includes(state));
  const worldStyle = { width: REFERENCE_WIDTH, left: (viewport.width - REFERENCE_WIDTH) / 2, transform: `scale(${projection.worldScale})` };
  return <div className="camera-preview" data-camera-fov={projection.fov}
    data-camera-viewmodel={projection.viewmodel} data-camera-third-person={projection.thirdPerson}
    data-camera-state={failed ? 'failed' : loading ? 'loading' : 'ready'}>
    {['world', 'shoulder'].map(name => <img key={`${name}-${attempt}`} className="camera-world"
      src={sceneReference(recording, name === 'shoulder').background} alt={name === 'world' ? 'CS2 固定机位环境' : 'CS2 固定肩后镜头'}
      hidden={name !== mode} draggable="false" style={worldStyle}
      onLoad={() => setBackgrounds(value => ({ ...value, [sceneReference(recording, name === 'shoulder').background]: 'ready' }))}
      onError={() => setBackgrounds(value => ({ ...value, [sceneReference(recording, name === 'shoulder').background]: 'failed' }))} />)}
    {reference.sky && <img className="camera-world camera-sky" src={reference.sky} alt="CS2 实机天空盒"
      style={{ ...worldStyle, maskImage: `url(${reference.mask})`, WebkitMaskImage: `url(${reference.mask})` }} />}
    {xray && <img className="camera-world camera-xray" src={`${REFERENCE_ASSETS}xray-${mode}.webp`}
      alt="CS2 同机位 CT X 光轮廓" style={worldStyle} />}
    {reference.unsupportedSky && <div className="camera-reference-note">此自定义天空盒尚无实机预览</div>}
    <canvas ref={canvas} className="camera-viewmodel" role="img" aria-label="实时持枪视角"
      style={{ visibility: projection.thirdPerson ? 'hidden' : 'visible' }} />
    {(loading || failed) && <div className="camera-preview-status" role="status">
      <span>{failed ? '镜头预览加载失败' : '正在准备镜头预览…'}</span>
      {failed && <button onClick={() => { setBackgrounds({}); setAttempt(value => value + 1); }}>重试</button>}
    </div>}
  </div>;
}
