import './recording-preview.css';
import React, { useEffect, useRef, useState } from 'react';
import { ArrowLeft, Check, Eye, EyeOff, Grip, Layers, MousePointer2, Move, RotateCcw, Save, Volume2, X } from 'lucide-react';
import { layoutToPreview, previewToLayout } from './anyHudAdapter.js';
import { ITEMS, STORAGE_KEY, getItem, getPlacement, isVisible, normalizePlacement, readDraft } from './previewModel.js';

import { SettingsButton, Switch } from '../../pages/settings/SettingsControls.jsx';
import ExistingRecordingControls from './ExistingRecordingControls.jsx';
import RecordingOptionHelp from '../../components/RecordingOptionHelp.jsx';
import RecordingOutputSettings from '../../components/RecordingOutputSettings.jsx';
import { previewSettings } from './recordingDraft.js';
import { RECORDING_PREVIEW_SECTIONS } from '../../pages/settings/recordingPresetSections.js';
import { useT } from '../../i18n/useT.js';
import { validateWarmupResolution } from '../../utils/warmupDefaults.js';
import { hasInvalidPlayerAliases } from '../../utils/playerAliases.js';
import { PREVIEW_PLAYER_NAMES } from './previewPlayers.js';
import CameraPreview from './CameraPreview.jsx';
import PreviewCrosshair from './PreviewCrosshair.jsx';
import { CROSSHAIR_PRESETS, crosshairPreset } from '../../utils/anyHudCrosshair.js';
import { REFERENCE_ASSETS } from './sceneReferences.js';
import Avatar from './PreviewAvatar.jsx';
import { NativeHealth, NativeAmmo, NativeBottomDecoration } from './NativeBottomHud.jsx';
import Scoreboard from './PreviewScoreboard.jsx';
import PreviewPresetActions from './PreviewPresetActions.jsx';
import SkyboxPreviewButton from './SkyboxPreviewButton.jsx';
import { previewViewport, projectHudPlacement, previewDragDelta } from './previewViewport.js';
import { useRecordingSettingsViewStore } from '../../stores/recordingSettingsViewStore.js';

const ASSETS = '/recording-preview/';
const VISUAL_LAYOUT_KEY = 'cs2-insight.recording-visual-layout.v1';
const TABS = RECORDING_PREVIEW_SECTIONS.map(section => ({ id: section.id.replace('rw-', ''), labelKey: section.labelKey }));
const NAMES = PREVIEW_PLAYER_NAMES;
function Weapon({ type = 'ak47', className = '' }) {
  return <img className={`game-weapon ${className}`} src={`/hud-death-notice/${type}.svg`} alt="" draggable="false" />;
}
function Radar({ pov }) {
  return <div className={`radar-content ${pov ? 'pov-radar' : 'demo-radar'}`}>
    {pov ? <svg viewBox="20 20 208 208" className="radar-image" role="img" aria-label="POV 圆形局部雷达"><defs><clipPath id="radar-circle"><circle cx="124" cy="124" r="103" /></clipPath></defs><image href={`${ASSETS}radar.jpg`} width="1680" height="1050" clipPath="url(#radar-circle)" /></svg>
      : <svg viewBox="4 4 240 240" className="radar-image" role="img" aria-label="Demo 方形全图雷达，显示双方十名玩家位置"><image href={`${ASSETS}demo-hud-reference.jpg`} width="1680" height="1050" /></svg>}
    <div className="location">{pov ? 'CT 起始点' : 'A 点斜坡'}</div>
  </div>;
}
const PLAYER_EQUIPMENT = ['m4a1_silencer', 'm4a1', 'awp', 'm4a1_silencer', 'm4a1', 'ak47', 'ak47', 'mp9', 'ak47', 'ak47'];
const PLAYER_MONEY = [2750, 50, 0, 600, 50, 2150, 3350, 4850, 3250, 3250];
function Topbar({ settings }) {
  const names = settings.playerNames;
  const numeric = settings.numeric;
  const card = index => <div key={NAMES[index]} className={`player-card ${!settings.pov && index === 0 ? 'observed-player' : ''}`}>
    {!settings.pov && <small className="player-name">{names[index]}</small>}
    <Avatar index={index} />
    {!settings.pov && <div className="player-details" aria-label={`${NAMES[index]} 血量 ${index === 0 ? 77 : 100}，金钱 ${PLAYER_MONEY[index]}，装备`}>
      <div className="player-hp"><span style={{ width: index === 0 ? '77%' : '100%' }} />{index === 0 ? 77 : 100}</div><b className="player-money">${PLAYER_MONEY[index]}</b><Weapon type={PLAYER_EQUIPMENT[index]} />
      <div className="player-utilities"><Weapon type="flashbang" /><Weapon type="hegrenade" />{index % 2 === 1 && <Weapon type="smokegrenade" />}</div>
      <Weapon type="armor" className="player-armor" />
    </div>}
  </div>;
  return <div className={`game-topbar ${settings.pov ? 'pov-topbar' : 'demo-topbar'} ${numeric ? 'numeric' : ''}`}>
    <div className="team-portraits">{numeric ? <b>5 <small>存活</small></b> : [0, 1, 2, 3, 4].map(card)}</div>
    <div className="round-score"><strong>1:27</strong><span><b>0</b><b>2</b></span>{!numeric && <small>♟ 5 &nbsp; ♟ 5</small>}</div>
    <div className="team-portraits">{numeric ? <b>5 <small>存活</small></b> : [5, 6, 7, 8, 9].map(card)}</div>
  </div>;
}
function KeyMouse({ mode }) {
  return <div className={`input-visual mode-${mode}`}>
    {mode !== 'mouse' && <div className="keys">
      <div className="key-row numbers"><i>1</i><i>2</i><i>3</i><i>4</i></div>
      <div className="key-row letters"><i>W</i><i>E</i><i>R</i></div>
      <div className="key-row"><i className="wide">SHIFT</i><i>A</i><i className="pressed">S</i><i>D</i><i>F</i></div>
      <div className="key-row"><i className="wide">CTRL</i><i className="space">SPACE</i></div>
    </div>}
    {mode !== 'keyboard' && <div className="mouse-visual"><span /><svg viewBox="0 0 76 110"><path d="M0 68 L18 64 M0 87 Q38 103 76 106" /></svg></div>}
  </div>;
}
function HudContent({ id, settings, events }) {
  switch (id) {
    case 'radar': return <Radar pov={settings.pov} />;
    case 'topbar': return <Topbar settings={settings} />;
    case 'killfeed': return <div className="killfeed-lines">{[8, 6, 5, 9, 7].slice(0, events.kills).map((victim, i) => <div key={victim} className={i === events.kills - 1 ? 'latest' : ''}><span className="ct">{settings.hideClanTags ? '' : '[TEAM] '}{settings.playerNames[0]}</span><Weapon type="ak47" />{i % 2 === 0 && <span className="headshot">⌖</span>}<span className="terrorist">{settings.playerNames[victim]}</span></div>)}</div>;
    case 'money': return <div className="game-money">$2750{settings.pov && <small>▣</small>}</div>;
    case 'health': return <NativeHealth />;
    case 'ammo': return <NativeAmmo />;
    case 'weapons': return <div className="game-equipment"><div><small>1</small><Weapon type="m4a1_silencer" /><span>M4A1 消音型 | 黑莲花</span></div><div><small>2</small><Weapon type="usp_silencer" /></div><div><small>3</small><Weapon type="knife" /></div><div className="grenades"><small>4</small><Weapon type="incgrenade" /><Weapon type="flashbang" /><Weapon type="hegrenade" /></div></div>;
    case 'identity': return settings.pov ? <div className="pov-identity"><svg viewBox="808 969 64 64" aria-label="CT 阵营标识"><defs><clipPath id="badge-circle"><circle cx="840" cy="1001" r="31" /></clipPath></defs><image href={`${ASSETS}portraits.jpg`} width="1680" height="1050" clipPath="url(#badge-circle)" /></svg></div> : <><div className="spectator-card"><b>{settings.playerNames[0]}</b><Avatar /><span>M4A1 消音型<small>黑莲花</small></span></div><div className="spectator-hints">[X] X 光 &nbsp; [MOUSE1] 下一名玩家 &nbsp; [SPACE] 视角 &nbsp; [CTRL] 总览</div></>;
    case 'bottomDecoration': return <NativeBottomDecoration kills={events.roundKills} />;
    case 'chat': return <div className="game-chat"><p>[ALL] <em>•</em> <span>{settings.playerNames[0]}</span> : This is a text chat preview</p><p>[CT] <em>•</em> <span>{settings.playerNames[1]}</span> : Nice shot!</p></div>;
    case 'voice': return <div className="game-voice-list">{(settings.voiceMode === 'all' ? [1, 8] : settings.voiceMode === 'enemy' ? [8] : [1]).map(index => <div key={index} className={`game-voice ${index > 4 ? 'enemy' : 'friendly'}`} data-voice-team={index > 4 ? 'enemy' : 'friendly'} aria-label={`${index > 4 ? '敌方' : '友方'}语音提示`}><Volume2 size={19} /><Avatar index={index} /><span><i>●</i><b>{settings.playerNames[index]}</b><small> @ {index > 4 ? '炸弹安放区 B' : '中门'}</small></span></div>)}</div>;
    case 'input': return <KeyMouse mode={settings.inputMode} />;
    case 'scoreboard': return <Scoreboard names={settings.playerNames} />;
    default: return null;
  }
}

export default function RecordingSettingsPreview({ recording: liveRecording, controls, outputControls, onAnyHudChange, onSaveAnyHud, anyHudSaveDisabled = false } = {}) {
  const embedded = Boolean(liveRecording);
  const [draft, setDraft] = useState(() => {
    try {
      if (!embedded) return readDraft(localStorage.getItem(STORAGE_KEY));
      const saved = JSON.parse(localStorage.getItem(VISUAL_LAYOUT_KEY) || '{}');
      return readDraft(JSON.stringify({ ...saved, recording: liveRecording }));
    } catch { return readDraft(null); }
  });
  const t = useT();
  const recording = liveRecording || draft.recording;
  const viewport = previewViewport(recording);
  const controlledLayout = embedded && Boolean(onAnyHudChange);
  const savedLayout = recording.warmup.anyhud;
  const chosenCrosshair = savedLayout?.enabled !== false ? crosshairPreset(savedLayout?.crosshairPreset) : null;
  const anyhud = controlledLayout || savedLayout ? Boolean(savedLayout && savedLayout.enabled !== false) : draft.anyhud;
  const layout = controlledLayout || savedLayout ? layoutToPreview(savedLayout, previewSettings(recording, anyhud), viewport) : draft.layout;
  useEffect(() => {
    if (!embedded || controlledLayout) return;
    try { localStorage.setItem(VISUAL_LAYOUT_KEY, JSON.stringify({ version: 2, layout, anyhud })); }
    catch { /* Layout editing remains available for this session. */ }
  }, [embedded, controlledLayout, layout, anyhud]);
  // Editing only controls the inspector; the saved layout remains active when it closes.
  const [editingAnyHud, setEditingAnyHud] = useState(false);
  const [layoutSaving, setLayoutSaving] = useState(false);
  const settings = previewSettings(recording, anyhud || editingAnyHud);
  const outputResolution = validateWarmupResolution(recording.warmup);
  const [tab, setTab] = useState('camera');
  useEffect(() => { if (!TABS.some(item => item.id === tab)) setTab('camera'); }, [tab]);
  const [selected, setSelected] = useState('input');
  const [events, setEvents] = useState({ kills: 3, roundKills: 3, scoreboard: false, flash: 0 });
  const [toast, setToast] = useState('');
  const [dirty, setDirty] = useState(false);
  const [hostWidth, setHostWidth] = useState(720);
  const stageScale = hostWidth / viewport.width;
  const stageScaleY = hostWidth / viewport.displayAspect / viewport.height;
  const stageHost = useRef(null);
  const drag = useRef(null);
  const sequenceTimers = useRef([]);
  const itemIds = Object.keys(ITEMS).filter(id => settings.pov ? id !== 'identity' : id !== 'bottomDecoration');
  useEffect(() => { if (!itemIds.includes(selected)) setSelected(settings.pov ? 'bottomDecoration' : 'identity'); }, [settings.pov, selected]);
  const selectedPlacement = getPlacement(selected, settings, layout, viewport);

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setHostWidth(entry.contentRect.width));
    observer.observe(stageHost.current);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(''), 3400);
    return () => clearTimeout(timer);
  }, [toast]);
  useEffect(() => {
    if (!events.kills || settings.persistent) return;
    const timer = setTimeout(() => setEvents(prev => ({ ...prev, kills: 0 })), 4000);
    return () => clearTimeout(timer);
  }, [settings.persistent, events.kills]);
  useEffect(() => {
    if (!events.flash) return;
    const timer = setTimeout(() => setEvents(prev => ({ ...prev, flash: 0 })), 2200);
    return () => clearTimeout(timer);
  }, [events.flash]);
  useEffect(() => () => sequenceTimers.current.forEach(clearTimeout), []);
  useEffect(() => {
    const keydown = event => {
      if (event.key === 'Escape') { setEvents(prev => ({ ...prev, scoreboard: false })); }
    };
    window.addEventListener('keydown', keydown);
    return () => window.removeEventListener('keydown', keydown);
  }, []);

  function updateRecording(updater) {
    setDraft(prev => ({ ...prev, recording: updater(prev.recording) }));
    setDirty(true);
  }
  function writeAnyHud(placements, enabled, previous = savedLayout) {
    const next = previewToLayout(previous, placements, enabled, settings, viewport);
    if (controlledLayout) onAnyHudChange(next);
    else setDraft(prev => ({ ...prev, anyhud:enabled, layout:placements,
      recording:{...prev.recording,warmup:{...prev.recording.warmup,anyhud:next}} }));
    setDirty(true);
  }
  function changeAnyhud(value) {
    setEditingAnyHud(value);
    drag.current = null;
  }
  function place(id, patch) {
    writeAnyHud({ ...layout, [id]: normalizePlacement(id, {...getPlacement(id, settings, layout, viewport), ...patch}, settings) }, true);
  }
  function resetPlacement() {
    const next = {...layout}; delete next[selected];
    writeAnyHud(next, true);
  }
  function save() {
    const resolution = validateWarmupResolution(recording.warmup);
    if (!resolution.ok) { setToast(t(resolution.messageKey, resolution.messageParams)); return; }
    if (hasInvalidPlayerAliases(recording.aliases)) { setToast(t('playerAliases.invalid')); return; }
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: 2, ...draft })); setDirty(false); setToast('预览草稿已保存到本机浏览器'); return true; }
    catch { setToast('浏览器存储不可用，当前预览仍可继续操作'); return false; }
  }
  async function saveLayout() {
    if (layoutSaving || anyHudSaveDisabled || (embedded && !onSaveAnyHud)) return;
    setLayoutSaving(true);
    try {
      const saved = embedded ? await onSaveAnyHud() : save();
      if (saved === true) {
        setEditingAnyHud(false);
        setDirty(false);
        setToast(embedded ? '布局已随录制设置保存' : '布局已保存到本机浏览器');
      } else if (embedded) setToast('布局未保存，请检查录制设置后重试');
    } catch (error) {
      setToast(`布局保存失败：${error?.message || '请重试'}`);
    } finally { setLayoutSaving(false); }
  }
  function reset() {
    setDraft(readDraft(null));
    sequenceTimers.current.forEach(clearTimeout);
    setEvents({ kills: 3, roundKills: 3, scoreboard: false, flash: 0 });
    setDirty(true); setToast('已恢复预览默认值；保存后才会覆盖草稿');
  }
  function simulateKills() {
    sequenceTimers.current.forEach(clearTimeout);
    setEvents(prev => ({ ...prev, kills: 1, roundKills: 1 }));
    sequenceTimers.current = [2, 3].map((kills, i) => setTimeout(() => setEvents(prev => ({ ...prev, kills, roundKills: kills })), (i + 1) * 650));
  }
  function pointerDown(event, id) {
    if (!editingAnyHud || event.button !== 0) return;
    event.preventDefault(); setSelected(id);
    const placement = getPlacement(id, settings, layout, viewport);
    drag.current = { id, clientX: event.clientX, clientY: event.clientY, x: placement.x, y: placement.y,
      projection: projectHudPlacement(getItem(id, settings), placement, viewport), scaleX: stageScale, scaleY: stageScaleY };
    event.currentTarget.setPointerCapture(event.pointerId);
  }
  function pointerMove(event, id) {
    const start = drag.current;
    if (!editingAnyHud || !start || start.id !== id) return;
    const delta = previewDragDelta(event.clientX - start.clientX, event.clientY - start.clientY, start.scaleX, start.scaleY, start.projection);
    place(id, { x: start.x + delta.x, y: start.y + delta.y });
  }


  return <div className={`recording-preview-app${embedded ? " recording-preview-embedded" : ""}`}>
    <header className="page-header">
      {!embedded && <a className="return-to-list" href="/settings?tab=recording" onClick={() => useRecordingSettingsViewStore.getState().setView('list')}><ArrowLeft size={15} />{t('record.settingsReturnToList')}</a>}
      <div className="header-primary">{!embedded && <div className="page-title"><h1>录制设置<span>交互预览</span></h1></div>}
        <div className="editor-toggle"><MousePointer2 size={16} /><RecordingOptionHelp label="AnyHUD">开启后可拖动、缩放或隐藏 HUD 组件。关闭只退出编辑并显示录制输出设置，调整后的布局继续生效；点击保存设置后用于后续录制。</RecordingOptionHelp><Switch ariaLabel="编辑 AnyHUD" checked={editingAnyHud} onChange={changeAnyhud} /></div>
      </div>
      {!embedded && <div className="header-secondary"><PreviewPresetActions recording={recording} updateRecording={updateRecording} onMessage={setToast} /><a href="/" className="back-link" aria-label="返回项目"><X size={18} /></a></div>}
    </header>
    <main>
      <section className="preview-shell" aria-label="录制画面综合预览">
        <div className={`preview-grid ${editingAnyHud ? 'editing' : ''}`}>
          <div className="viewport-column">
            <div className="viewport-frame"><div ref={stageHost} className="viewport-host"
              data-source-aspect={viewport.sourceAspect} data-display-aspect={viewport.displayAspect}
              style={{ width: `${viewport.hostWidthPercent}%`, aspectRatio: viewport.displayAspect }}>
              <div className="game-stage" style={{ width: viewport.width, transform: `scale(${stageScale}, ${stageScaleY})` }}>
                <CameraPreview recording={recording} viewportScale={stageScale} xray={settings.xray} />
                {settings.crosshair && !chosenCrosshair?.hidden && (chosenCrosshair
                  ? <PreviewCrosshair className="game-crosshair" color={chosenCrosshair.color} size={26 * viewport.height / 1080} />
                  : <div className="game-crosshair">+</div>)}
                {!settings.hideTarget && <div className="target-name-sample" style={{ left: viewport.width / 2 - 200 }}>敌人：{settings.playerNames[8]}</div>}
                {settings.grenadePip && <><div className="grenade-pip-sample"><img src={`${REFERENCE_ASSETS}grenade-pip.webp`} alt="CS2 实机投掷物画中窗" /></div><div className="reference-overlay" style={{ width: 1680, left: (viewport.width - 1680) / 2 }}><img className="grenade-trajectory-reference" src={`${REFERENCE_ASSETS}grenade-trajectory.webp`} alt="CS2 实机投掷物轨迹" /></div></>}
                {settings.demoPlayback && <div className="demo-playback-sample"><img src={`${REFERENCE_ASSETS}demo-controls.webp`} alt="CS2 实机 Demo 进度条与回放控制条" /><span className="demo-observed-name">{settings.playerNames[0]}</span></div>}
                {itemIds.map(id => {
                  const item = getItem(id, settings);
                  if (!isVisible(id, settings, layout, events)) return null;
                  const p = getPlacement(id, settings, layout, viewport);
                  const projected = projectHudPlacement(item, p, viewport);
                  // CS2 raises its bottom HUD above the expanded DemoUI; the
                  // controls must not paint over the spectator card/equipment.
                  const aboveDemoControls = ['money', 'health', 'ammo', 'weapons', 'identity', 'bottomDecoration', 'chat', 'voice'].includes(id)
                    || (id === 'input' && ['bottom_center', 'weapon_right'].includes(settings.inputPosition));
                  if (settings.demoPlayback && aboveDemoControls && !(settings.anyhud && layout[id] && !layout[id].defaultPosition)) projected.y = Math.max(0, projected.y - 86);
                  return <div key={id} data-hud={id} className={`hud-item ${editingAnyHud ? 'editable' : ''} ${editingAnyHud && selected === id ? 'selected' : ''} hud-${id}`} style={{ left: projected.x, top: projected.y, width: item.w, height: item.h, transform: `scale(${projected.scale})` }}
                    tabIndex={editingAnyHud ? 0 : undefined} role={editingAnyHud ? 'button' : undefined} aria-label={editingAnyHud ? `编辑${item.name}` : undefined}
                    onFocus={() => editingAnyHud && setSelected(id)} onPointerDown={event => pointerDown(event, id)} onPointerMove={event => pointerMove(event, id)} onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}
                    onKeyDown={event => { if (!editingAnyHud) return; const delta = event.shiftKey ? 10 : 2; const keys = { ArrowLeft: [-delta, 0], ArrowRight: [delta, 0], ArrowUp: [0, -delta], ArrowDown: [0, delta] }; if (keys[event.key]) { event.preventDefault(); place(id, { x: p.x + keys[event.key][0], y: p.y + keys[event.key][1] }); } }}>
                    {editingAnyHud && selected === id && <span className="selection-label">{item.name}<Move size={15} /></span>}
                    <HudContent id={id} settings={settings} events={events} />
                  </div>;
                })}
                {!!events.flash && settings.flash && <div key={events.flash} className="flash-overlay" style={{ '--flash-opacity': settings.pov ? 1 : settings.flashOpacity }} />}
              </div>
            </div></div>
            <div className="scene-tools"><SkyboxPreviewButton
              key={recording.skyboxId}
              skyboxId={recording.skyboxId}
            /><div>
              <button disabled={!settings.killfeed} onClick={simulateKills}>击杀演示</button>
              <button disabled={!settings.flash} onClick={() => setEvents(prev => ({ ...prev, flash: Date.now() }))}>闪光</button>
              <button disabled={!settings.scoreboard} aria-pressed={events.scoreboard} className={events.scoreboard ? 'active' : ''} onClick={() => setEvents(prev => ({ ...prev, scoreboard: !prev.scoreboard }))}>TAB 积分板</button>
            </div></div>
          </div>
          <aside className="preview-sidebar">
            <div className="compact-line"><RecordingOptionHelp label="录制方式">使用 Free 现有的 OBS 录制流程。</RecordingOptionHelp><strong>OBS</strong></div>
            {editingAnyHud ? <div className="layout-inspector">
              <div className="sidebar-title"><Move size={15} /><strong>布局编辑</strong><span>AnyHUD</span></div>
              <p className="sidebar-description">选中画面中的组件，或从列表选择。关闭上方开关退出编辑，已调整的布局继续生效。</p>
              <label className="field-label" htmlFor="component-select">当前组件</label><select id="component-select" value={selected} onChange={e => setSelected(e.target.value)}>{itemIds.map(id => <option key={id} value={id}>{id === 'identity' ? '观战名片' : ITEMS[id].name}{layout[id]?.hidden ? '（已隐藏）' : ''}</option>)}</select>
              {!isVisible(selected, settings, layout, events) && <p className="inspector-note">{layout[selected]?.hidden ? '此组件已在布局中隐藏。' : selected === 'scoreboard' ? '点击画面下方 TAB 积分板可显示。' : selected === 'killfeed' && settings.killfeed ? '点击“击杀演示”显示示例。' : '需先打开下方对应的显示设置。'}</p>}
              <div className="inspector-label"><label htmlFor="component-scale">大小</label><b>{Math.round(selectedPlacement.scale * 100)}%</b></div>
              <input id="component-scale" aria-label="组件大小" type="range" min="0.5" max="1.75" step="0.05"
                className="cs2-data-slider"
                style={{ '--cs2-range-progress': `${((selectedPlacement.scale - 0.5) / 1.25) * 100}%` }}
                value={selectedPlacement.scale} onChange={e => place(selected, { scale: Number(e.target.value) })} />
              <div className="coordinates">{['x', 'y'].map(axis => <label key={axis}>{axis.toUpperCase()}<input aria-label={`组件 ${axis.toUpperCase()} 位置`} type="number" value={Math.round(selectedPlacement[axis])} onChange={e => place(selected, { [axis]: Number(e.target.value) })} /></label>)}</div>
              <button className="inspector-action" onClick={() => place(selected, { hidden: !selectedPlacement.hidden })}>{selectedPlacement.hidden ? <Eye size={15} /> : <EyeOff size={15} />}{selectedPlacement.hidden ? '显示此组件' : '隐藏此组件'}</button>
              <button className="inspector-action" onClick={resetPlacement}><RotateCcw size={15} />重置此组件</button>
              <button className="inspector-action" onClick={() => writeAnyHud({}, Boolean(savedLayout?.crosshairPreset), savedLayout?.crosshairPreset ? { crosshairPreset: savedLayout.crosshairPreset } : null)}><RotateCcw size={15} />恢复全部默认布局</button>
              <SettingsButton variant="primary" icon={Save} busy={layoutSaving}
                className="mt-3 w-full justify-center" disabled={layoutSaving || anyHudSaveDisabled || (embedded && !onSaveAnyHud)} onClick={saveLayout}>
                {layoutSaving ? '正在保存…' : '保存布局'}
              </SettingsButton>
              <div className="layout-tip"><Grip size={16} /><p>选中后也可用方向键微调<br /><small>Shift + 方向键：快速移动</small></p></div>
              <p className="prototype-note">保存布局会一并保存当前录制设置。位置按游戏画幅计算，HUD 与成片一起拉伸。</p>
            </div> : <div className="preview-output-controls" aria-label="录制输出设置">
              {outputControls || <RecordingOutputSettings compact id="preview-canvas"
                warmupOpts={recording.warmup}
                patchWarmup={patch => updateRecording(prev => ({ ...prev, warmup: { ...prev.warmup, ...patch } }))}
                warmupResolutionError={outputResolution.ok ? '' : t(outputResolution.messageKey, outputResolution.messageParams)}
                obsTransEnabled={recording.transition.enabled} obsTransName={recording.transition.name}
                obsTransDurationMs={recording.transition.durationMs}
                setObsTransEnabled={enabled => updateRecording(prev => ({ ...prev, transition: { ...prev.transition, enabled } }))}
                setObsTransName={name => updateRecording(prev => ({ ...prev, transition: { ...prev.transition, name } }))}
                setObsTransDurationMs={durationMs => updateRecording(prev => ({ ...prev, transition: { ...prev.transition, durationMs } }))}
              />}
            </div>}

          </aside>
        </div>
      </section>

      <section className="settings-shell" aria-label="录制设置选项">
        <div className="settings-tabs" role="tablist" aria-label="设置分类">
          {TABS.map(({ id, labelKey }) => <button key={id} role="tab" id={`tab-${id}`} aria-controls={`panel-${id}`} aria-selected={tab === id} className={tab === id ? 'active' : ''} onClick={() => setTab(id)}>{t(labelKey)}</button>)}
        </div>
        <div className="settings-content original-recording-controls" data-category={tab} role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
          {tab === 'hud' && (
              <div className="crosshair-presets">
                <div className="crosshair-heading"><RecordingOptionHelp label="准星预设">四种预设共用固定的静态十字形状和大小，仅颜色不同。录制时通过 CS2 原生指令使用本地准星，位置固定在画面中心。附加预热控制台中的准星指令仍可覆盖此预设。</RecordingOptionHelp></div>
                <div className="crosshair-colors" role="radiogroup" aria-label="准星颜色预设">
                  <button type="button" role="radio" aria-checked={!chosenCrosshair}
                    onClick={() => writeAnyHud(layout, anyhud, { ...savedLayout, crosshairPreset: null })}>跟随游戏</button>
                  {CROSSHAIR_PRESETS.map(preset => <button type="button" key={preset.id} role="radio"
                    aria-checked={chosenCrosshair?.id === preset.id} aria-label={preset.hidden ? preset.label : `${preset.label}准星`} title={preset.hidden ? '隐藏准星' : preset.color}
                    onClick={() => writeAnyHud(layout, true, { ...savedLayout, crosshairPreset: preset.id })}>
                    <span className="crosshair-swatch">{preset.hidden ? <span aria-hidden="true" style={{ color: '#FFFFFF' }}>—</span> : <PreviewCrosshair color={preset.color} size={14} />}</span><span>{preset.label}</span>
                  </button>)}
                </div>
              </div>
          )}
          {controls || <ExistingRecordingControls recording={recording} update={updateRecording} />}
        </div>
      </section>
    </main>
    {!embedded && <footer className="page-footer"><div><span className="draft-dot" /><span>预览草稿{dirty ? ' · 有未保存的调整' : ''}</span><small>仅保存到本机浏览器，尚未应用到实际录制。</small></div><div><button className="secondary-button" onClick={save}>保存设置</button><button className="secondary-button" onClick={() => { setEditingAnyHud(false); try { setDraft(readDraft(localStorage.getItem(STORAGE_KEY))); setDirty(false); setToast('已取消未保存的预览调整'); } catch { setToast('无法读取已保存草稿'); } }}>取消</button><button className="primary-button" disabled title="当前为布局预览，尚未连接实际录制">开始录制</button></div></footer>}
    {toast && <div className="toast" role="status"><Check size={17} />{toast}</div>}

  </div>;
}
