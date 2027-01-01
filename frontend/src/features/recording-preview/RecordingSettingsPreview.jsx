import './recording-preview.css';
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ArrowLeft, Check, Eye, EyeOff, MousePointer2, Move, RotateCcw, Save, Volume2, X } from 'lucide-react';
import { layoutToPreview, previewToLayout } from './anyHudAdapter.js';
import { ITEMS, STORAGE_KEY, getPlacement, inspectPreviewItem, isVisible, projectPreviewItems, normalizePlacement, readDraft } from './previewModel.js';

import { SettingsButton } from '../../pages/settings/SettingsControls.jsx';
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
import { resolveMapAppearance } from '../../utils/recordingMapOverrides.js';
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
  const t = useT();
  return <div className={`radar-content ${pov ? 'pov-radar' : 'demo-radar'}`}>
    {pov ? <svg viewBox="20 20 208 208" className="radar-image" role="img" aria-label={t('record.preview.radarPov')}><defs><clipPath id="radar-circle"><circle cx="124" cy="124" r="103" /></clipPath></defs><image href={`${ASSETS}radar.jpg`} width="1680" height="1050" clipPath="url(#radar-circle)" /></svg>
      : <svg viewBox="4 4 240 240" className="radar-image" role="img" aria-label={t('record.preview.radarDemo')}><image href={`${ASSETS}demo-hud-reference.jpg`} width="1680" height="1050" /></svg>}
    <div className="location">{pov ? t('record.preview.spawn') : t('record.preview.ramp')}</div>
  </div>;
}
const PLAYER_EQUIPMENT = ['m4a1_silencer', 'm4a1', 'awp', 'm4a1_silencer', 'm4a1', 'ak47', 'ak47', 'mp9', 'ak47', 'ak47'];
const PLAYER_MONEY = [2750, 50, 0, 600, 50, 2150, 3350, 4850, 3250, 3250];
function Topbar({ settings }) {
  const t = useT();
  const names = settings.playerNames;
  const numeric = settings.numeric;
  const card = index => <div key={NAMES[index]} className={`player-card ${!settings.pov && index === 0 ? 'observed-player' : ''}`}>
    {!settings.pov && <small className="player-name">{names[index]}</small>}
    <Avatar index={index} />
    {!settings.pov && <div className="player-details" aria-label={t('record.preview.playerEquipment', { name: NAMES[index], hp: index === 0 ? 77 : 100, money: PLAYER_MONEY[index] })}>
      <div className="player-hp"><span style={{ width: index === 0 ? '77%' : '100%' }} />{index === 0 ? 77 : 100}</div><b className="player-money">${PLAYER_MONEY[index]}</b><Weapon type={PLAYER_EQUIPMENT[index]} />
      <div className="player-utilities"><Weapon type="flashbang" /><Weapon type="hegrenade" />{index % 2 === 1 && <Weapon type="smokegrenade" />}</div>
      <Weapon type="armor" className="player-armor" />
    </div>}
  </div>;
  return <div className={`game-topbar ${settings.pov ? 'pov-topbar' : 'demo-topbar'} ${numeric ? 'numeric' : ''}`}>
    <div className="team-portraits">{numeric ? <b>5 <small>{t('record.preview.alive')}</small></b> : [0, 1, 2, 3, 4].map(card)}</div>
    <div className="round-score"><strong>1:27</strong><span><b>0</b><b>2</b></span>{!numeric && <small>♟ 5 &nbsp; ♟ 5</small>}</div>
    <div className="team-portraits">{numeric ? <b>5 <small>{t('record.preview.alive')}</small></b> : [5, 6, 7, 8, 9].map(card)}</div>
  </div>;
}
function KeyMouse({ mode }) {
  return <div className={`input-visual mode-${mode}`}>
    {mode !== 'mouse' && <div className="keys">
      <div className="key-row numbers"><i>1</i><i>2</i><i>3</i><i>4</i></div>
      <div className="key-row letters"><i className="wide">TAB</i><i>W</i><i>E</i><i>R</i></div>
      <div className="key-row"><i className="wide">SHIFT</i><i>A</i><i className="pressed">S</i><i>D</i><i>F</i></div>
      <div className="key-row"><i className="wide">CTRL</i><i className="space">SPACE</i></div>
    </div>}
    {mode !== 'keyboard' && <div className="mouse-visual"><span /><svg viewBox="0 0 76 110"><path d="M0 68 L18 64 M0 87 Q38 103 76 106" /></svg></div>}
  </div>;
}
function HudContent({ id, settings, events }) {
  const t = useT();
  switch (id) {
    case 'radar': return <Radar pov={settings.pov} />;
    case 'topbar': return <Topbar settings={settings} />;
    case 'killfeed': return <div className="killfeed-lines">{[8, 6, 5, 9, 7].slice(0, events.kills).map((victim, i) => <div key={victim} className={i === events.kills - 1 ? 'latest' : ''}><span className="ct">{settings.hideClanTags ? '' : '[TEAM] '}{settings.playerNames[0]}</span><Weapon type="ak47" />{i % 2 === 0 && <span className="headshot">⌖</span>}<span className="terrorist">{settings.playerNames[victim]}</span></div>)}</div>;
    case 'money': return <div className="game-money">$2750{settings.pov && <small>▣</small>}</div>;
    case 'health': return <NativeHealth />;
    case 'ammo': return <NativeAmmo />;
    case 'weapons': return <div className="game-equipment"><div><small>1</small><Weapon type="m4a1_silencer" /><span>{t('record.preview.equipmentName')}</span></div><div><small>2</small><Weapon type="usp_silencer" /></div><div><small>3</small><Weapon type="knife" /></div><div className="grenades"><small>4</small><Weapon type="incgrenade" /><Weapon type="flashbang" /><Weapon type="hegrenade" /></div></div>;
    case 'identity': return settings.pov ? <div className="pov-identity"><svg viewBox="808 969 64 64" aria-label={t('record.preview.ctLogo')}><defs><clipPath id="badge-circle"><circle cx="840" cy="1001" r="31" /></clipPath></defs><image href={`${ASSETS}portraits.jpg`} width="1680" height="1050" clipPath="url(#badge-circle)" /></svg></div> : <><div className="spectator-card"><b>{settings.playerNames[0]}</b><Avatar /><span>{t('record.preview.m4')}<small>{t('record.preview.skin')}</small></span></div><div className="spectator-hints">{t('record.preview.spectatorHints')}</div></>;
    case 'bottomDecoration': return <NativeBottomDecoration kills={events.roundKills} />;
    case 'radio': return <div className="game-chat"><p>[CT] <em>●</em> <span>{settings.playerNames[1]}</span>
      <span className="radio-location"> ﹫{t('record.preview.spawn')}</span> <span>{t('record.preview.radioExample')}</span></p></div>;
    case 'chat': return <div className="game-chat"><p>[ALL] <em>•</em> <span>{settings.playerNames[0]}</span> : This is a text chat preview</p><p>[CT] <em>•</em> <span>{settings.playerNames[1]}</span> : Nice shot!</p></div>;
    case 'voice': return <div className="game-voice-list">{(settings.voiceMode === 'all' ? [1, 8] : settings.voiceMode === 'enemy' ? [8] : [1]).map(index => <div key={index} className={`game-voice ${index > 4 ? 'enemy' : 'friendly'}`} data-voice-team={index > 4 ? 'enemy' : 'friendly'} aria-label={index > 4 ? t('record.preview.enemyVoice') : t('record.preview.teamVoice')}><Volume2 size={19} /><Avatar index={index} /><span><i>●</i><b>{settings.playerNames[index]}</b><small> @ {index > 4 ? t('record.preview.bombsite') : t('record.preview.midDoors')}</small></span></div>)}</div>;
    case 'input': return <KeyMouse mode={settings.inputMode} />;
    case 'scoreboard': return <Scoreboard names={settings.playerNames} />;
    default: return null;
  }
}

// Some stock panels reserve a large empty area for variable-length text.
// Measure only the painted preview rows/icons. Store relative bounds so that
// dragging, HUD scaling and OBS stretching do not require fresh DOM reads.
function useHudContentBounds(host, visibleIds, kills, voiceMode) {
  const [bounds, setBounds] = useState({});
  useLayoutEffect(() => {
    if (!visibleIds || !host.current) return;
    const nodes = host.current.querySelectorAll(
      '.game-voice, .game-chat p, .game-equipment small, .game-equipment img, .game-equipment span, .killfeed-lines > div'
    );
    function measure() {
      const next = {};
      for (const node of nodes) {
        const owner = node.closest('[data-hud]');
        if (!owner) continue;
        const frame = owner.getBoundingClientRect(), rect = node.getBoundingClientRect();
        if (!frame.width || !frame.height || !rect.width || !rect.height) continue;
        (next[owner.dataset.hud] ??= []).push({
          x: (rect.left - frame.left) / frame.width, y: (rect.top - frame.top) / frame.height,
          w: rect.width / frame.width, h: rect.height / frame.height,
        });
      }
      setBounds(next);
    }
    measure();
    const observer = new ResizeObserver(measure);
    nodes.forEach(node => observer.observe(node));
    return () => observer.disconnect();
  }, [host, visibleIds, kills, voiceMode]);
  return bounds;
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
  const layoutActive = anyhud && (savedLayout?.defaultVisible === false ||
    Object.values(layout).some(item => item.hidden || !item.defaultPosition));
  const settings = previewSettings(recording, anyhud || editingAnyHud);
  const outputResolution = validateWarmupResolution(recording.warmup);
  const [tab, setTab] = useState('camera');
  const [weatherPaused, setWeatherPaused] = useState(() =>
    typeof window !== 'undefined' && !!window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches);
  const [compare, setCompare] = useState(false);
  const [localMap, setLocalMap] = useState('');
  const editingMap = embedded ? recording.editingMap : localMap;
  const { recording_weather_effect: weatherEffectId, recording_map_material: mapMaterialId } =
    resolveMapAppearance({ recording_weather_effect: recording.weatherEffectId,
      recording_map_material: recording.mapMaterialId, recording_map_overrides: recording.mapOverrides }, editingMap);
  useEffect(() => { setCompare(false); }, [tab, editingMap, weatherEffectId, mapMaterialId, recording.skyboxId]);
  const sceneRecording = tab === 'scene' && compare ? {
    ...recording, weatherEffectId: 'default', mapMaterialId: 'default', skyboxId: 'default',
    capture: { ...recording.capture, skybox_id: 'default' },
  } : editingMap ? { ...recording, editingMap, weatherEffectId, mapMaterialId } : recording;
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
  const itemIds = Object.keys(ITEMS).filter(id => settings.pov ? id !== 'identity' : id !== 'bottomDecoration' && id !== 'radio');
  useEffect(() => { if (!itemIds.includes(selected)) setSelected(settings.pov ? 'bottomDecoration' : 'identity'); }, [settings.pov, selected]);
  const previewItems = projectPreviewItems(itemIds, settings, layout, events, viewport);
  const visibleIds = editingAnyHud && previewItems.filter(entry => entry.visible).map(entry => entry.id).join(',');
  const contentBounds = useHudContentBounds(stageHost, visibleIds, events.kills, settings.voiceMode);
  const inspection = editingAnyHud ? inspectPreviewItem(previewItems, selected, viewport, contentBounds) : null;
  const visibilityOnly = ITEMS[selected].visibilityOnly;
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
  function toggleLayoutEditor() {
    setEditingAnyHud(open => !open);
    drag.current = null;
  }
  // Editing uses source pixels. Convert back to the legacy travel plane once
  // at the storage boundary, preserving the other axis and any DemoUI lift.
  const pixelScale = viewport.pixelHeight / viewport.height;
  function place(id, patch) {
    const { item, p, projected } = previewItems.find(entry => entry.id === id);
    let next;
    if (patch.hidden !== undefined) {
      next = { ...p, hidden: patch.hidden };
      if (!layout[id] || layout[id].defaultPosition) next.defaultPosition = true;
    } else {
      const scale = patch.scale ?? p.scale;
      const ratios = projectHudPlacement(item, { ...p, scale }, viewport);
      const position = previewDragDelta(patch.x ?? projected.x * pixelScale, patch.y ?? projected.y * pixelScale,
        pixelScale, pixelScale, ratios);
      next = normalizePlacement(id, { ...p, ...position, scale }, settings);
    }
    writeAnyHud({ ...layout, [id]: next }, true);
  }
  function resetPlacement() {
    const next = {...layout}; delete next[selected];
    writeAnyHud(next, true);
  }
  function save() {
    const resolution = validateWarmupResolution(recording.warmup);
    if (!resolution.ok) { setToast(t(resolution.messageKey, resolution.messageParams)); return; }
    if (hasInvalidPlayerAliases(recording.aliases)) { setToast(t('playerAliases.invalid')); return; }
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify({ version: 2, ...draft })); setDirty(false); setToast(t('record.preview.savedDraft')); return true; }
    catch { setToast(t('record.preview.storageError')); return false; }
  }
  async function saveLayout() {
    if (layoutSaving || anyHudSaveDisabled || (embedded && !onSaveAnyHud)) return;
    setLayoutSaving(true);
    try {
      const saved = embedded ? await onSaveAnyHud() : save();
      if (saved === true) {
        setEditingAnyHud(false);
        setDirty(false);
        setToast(embedded ? t('record.preview.layoutSaved') : t('record.preview.layoutSavedLocal'));
      } else if (embedded) setToast(t('record.preview.checkSettings'));
    } catch (error) {
      setToast(t('record.preview.saveFailed', { error: error?.message || t('record.preview.tryAgain') }));
    } finally { setLayoutSaving(false); }
  }
  function reset() {
    setDraft(readDraft(null));
    sequenceTimers.current.forEach(clearTimeout);
    setEvents({ kills: 3, roundKills: 3, scoreboard: false, flash: 0 });
    setDirty(true); setToast(t('record.preview.defaultsRestored'));
  }
  function simulateKills() {
    sequenceTimers.current.forEach(clearTimeout);
    setEvents(prev => ({ ...prev, kills: 1, roundKills: 1 }));
    sequenceTimers.current = [2, 3].map((kills, i) => setTimeout(() => setEvents(prev => ({ ...prev, kills, roundKills: kills })), (i + 1) * 650));
  }
  function pointerDown(event, id) {
    if (!editingAnyHud || event.button !== 0) return;
    event.preventDefault(); setSelected(id);
    if (ITEMS[id].visibilityOnly) return;
    const { projected } = previewItems.find(entry => entry.id === id);
    drag.current = { id, clientX: event.clientX, clientY: event.clientY, x: projected.x, y: projected.y,
      scaleX: stageScale, scaleY: stageScaleY };
    event.currentTarget.setPointerCapture(event.pointerId);
  }
  function pointerMove(event, id) {
    const start = drag.current;
    if (!editingAnyHud || !start || start.id !== id) return;
    place(id, {
      x: (start.x + (event.clientX - start.clientX) / start.scaleX) * pixelScale,
      y: (start.y + (event.clientY - start.clientY) / start.scaleY) * pixelScale,
    });
  }


  return <div className={`recording-preview-app${embedded ? " recording-preview-embedded" : ""}`}>
    <header className="page-header">
      {!embedded && <a className="return-to-list" href="/settings?tab=recording" onClick={() => useRecordingSettingsViewStore.getState().setView('list')}><ArrowLeft size={15} />{t('record.settingsReturnToList')}</a>}
      <div className="header-primary">{!embedded && <div className="page-title"><h1>{t('record.preview.title')}<span>{t('record.preview.interactive')}</span></h1></div>}
        <div className="layout-actions">
          <RecordingOptionHelp label="AnyHUD">{t('record.preview.anyHudHelp')}</RecordingOptionHelp>
          {!editingAnyHud && layoutActive && <span className="layout-active">
            <Check size={14} aria-hidden="true" />{t('record.preview.layoutActive')}
          </span>}
          <SettingsButton icon={MousePointer2} aria-expanded={editingAnyHud} disabled={layoutSaving} onClick={toggleLayoutEditor}>
            {editingAnyHud ? t('record.preview.exitEdit') : t('record.preview.editHud')}
          </SettingsButton>
        </div>
      </div>
      {!embedded && <div className="header-secondary"><PreviewPresetActions recording={recording} updateRecording={updateRecording} onMessage={setToast} /><a href="/" className="back-link" aria-label={t('record.preview.back')}><X size={18} /></a></div>}
    </header>
    <main>
      <section className="preview-shell" aria-label={t('record.preview.canvas')}>
        <div className={`preview-grid ${editingAnyHud ? 'editing' : ''}`}>
          <div className="viewport-column">
            <div className="viewport-frame"><div ref={stageHost} className="viewport-host"
              data-source-aspect={viewport.sourceAspect} data-display-aspect={viewport.displayAspect}
              style={{ width: `${viewport.hostWidthPercent}%`, aspectRatio: viewport.displayAspect }}>
              <div className="game-stage" style={{ width: viewport.width, transform: `scale(${stageScale}, ${stageScaleY})` }}>
                <CameraPreview recording={sceneRecording} weatherPaused={weatherPaused} viewportScale={stageScale} xray={settings.xray} />
                {settings.crosshair && !chosenCrosshair?.hidden && (chosenCrosshair
                  ? <PreviewCrosshair className="game-crosshair" color={chosenCrosshair.color} size={26 * viewport.height / 1080} />
                  : <div className="game-crosshair">+</div>)}
                {!settings.hideTarget && <div className="target-name-sample" style={{ left: viewport.width / 2 - 200 }}>{t('record.preview.enemyTarget', { name: settings.playerNames[8] })}</div>}
                {settings.grenadePip && <><div className="grenade-pip-sample"><img src={`${REFERENCE_ASSETS}grenade-pip.webp`} alt={t('record.preview.grenadePip')} /></div><div className="reference-overlay" style={{ width: 1680, left: (viewport.width - 1680) / 2 }}><img className="grenade-trajectory-reference" src={`${REFERENCE_ASSETS}grenade-trajectory.webp`} alt={t('record.preview.trajectory')} /></div></>}
                {settings.demoPlayback && <div className="demo-playback-sample"><img src={`${REFERENCE_ASSETS}demo-controls.webp`} alt={t('record.preview.playback')} /><span className="demo-observed-name">{settings.playerNames[0]}</span></div>}
                {previewItems.map(({ id, item, visible, projected }) => {
                  if (!visible) return null;
                  return <div key={id} data-hud={id} className={`hud-item ${editingAnyHud ? 'editable' : ''} ${editingAnyHud && selected === id ? 'selected' : ''} hud-${id}`} style={{ left: projected.x, top: projected.y, width: item.w, height: item.h, transform: `scale(${projected.scale})` }}
                    tabIndex={editingAnyHud ? 0 : undefined} role={editingAnyHud ? 'button' : undefined} aria-label={editingAnyHud ? t('record.preview.editComponent', { component: t(item.nameKey) }) : undefined}
                    onFocus={() => editingAnyHud && setSelected(id)} onPointerDown={event => pointerDown(event, id)} onPointerMove={event => pointerMove(event, id)} onPointerUp={() => { drag.current = null; }} onPointerCancel={() => { drag.current = null; }}
                    onKeyDown={event => { if (!editingAnyHud || item.visibilityOnly) return; const delta = event.shiftKey ? 10 : 2; const keys = { ArrowLeft: [-delta, 0], ArrowRight: [delta, 0], ArrowUp: [0, -delta], ArrowDown: [0, delta] }; if (keys[event.key]) { event.preventDefault(); place(id, { x: projected.x * pixelScale + keys[event.key][0], y: projected.y * pixelScale + keys[event.key][1] }); } }}>
                    {editingAnyHud && selected === id && <span className="selection-label">{t(item.nameKey)}{!item.visibilityOnly && <Move size={15} />}</span>}
                    <HudContent id={id} settings={settings} events={events} />
                  </div>;
                })}
                {inspection?.intersections.map((rect, i) => <div key={i} aria-hidden="true" className="hud-intersection" style={rect} />)}
                {!!events.flash && settings.flash && <div key={events.flash} className="flash-overlay" style={{ '--flash-opacity': settings.pov ? 1 : settings.flashOpacity }} />}
              </div>
            </div></div>
            <div className="scene-tools">
              {tab === 'scene' && <span className="mapfx-tools">
                {t('record.scene.sim')}
                <button type="button" aria-pressed={compare} className={compare ? 'active' : ''}
                  onClick={() => setCompare(v => !v)}>{t(compare ? 'record.scene.restore' : 'record.scene.compare')}</button>
                <button type="button" disabled={compare} aria-pressed={weatherPaused}
                  onClick={() => setWeatherPaused(v => !v)}>{t(weatherPaused ? 'record.scene.resume' : 'record.scene.pause')}</button>
              </span>}
              <SkyboxPreviewButton
              key={recording.skyboxId}
              skyboxId={recording.skyboxId}
            /><div>
              <button disabled={!settings.killfeed} onClick={simulateKills}>{t('record.preview.simulateKills')}</button>
              <button disabled={!settings.flash} onClick={() => setEvents(prev => ({ ...prev, flash: Date.now() }))}>{t('record.preview.flash')}</button>
              <button disabled={!settings.scoreboard} aria-pressed={events.scoreboard} className={events.scoreboard ? 'active' : ''} onClick={() => setEvents(prev => ({ ...prev, scoreboard: !prev.scoreboard }))}>{t('record.preview.scoreboard')}</button>
            </div></div>
          </div>
          <aside className="preview-sidebar">
            <div className="compact-line"><RecordingOptionHelp label={t('record.preview.capture')}>{t('record.preview.captureHelp')}</RecordingOptionHelp><strong>OBS</strong></div>
            {editingAnyHud ? <div className="layout-inspector">
              <div className="sidebar-title"><Move size={15} /><strong>{t('record.preview.layout')}</strong><span>AnyHUD</span></div>
              <p className="sidebar-description">{t('record.preview.layoutHelp')}</p>
              <label className="field-label" htmlFor="component-select">{t('record.preview.component')}</label><select id="component-select" value={selected} onChange={e => setSelected(e.target.value)}>{itemIds.map(id => <option key={id} value={id}>{t(ITEMS[id].nameKey)}{layout[id]?.hidden ? t('record.preview.hidden') : ''}</option>)}</select>
              {!isVisible(selected, settings, layout, events) && <p className="inspector-note">{layout[selected]?.hidden ? t('record.preview.hiddenHint') : selected === 'scoreboard' ? t('record.preview.showTable') : selected === 'killfeed' && settings.killfeed ? t('record.preview.showKillfeed') : t('record.preview.enableSetting')}</p>}
              {visibilityOnly && <p className="inspector-note">{t('record.preview.radioHint')}</p>}
              {inspection && !visibilityOnly && <div className="hud-measurements">
                <div><span>{t(viewport.hasResolution ? 'record.preview.sourceFrame' : 'record.preview.referenceFrame')}</span><b>{viewport.pixelWidth} × {viewport.pixelHeight}</b></div>
                <div><span>{t('record.preview.panelSize')}</span><b>{inspection.width} × {inspection.height} px</b></div>
                {selected === 'input' && <div><span>{t('record.preview.inputContent')}</span><b>{inspection.contentWidth} × {inspection.contentHeight} px</b></div>}
              </div>}
              {inspection?.overlaps.length > 0 && <div role="status" className="inspector-note overlap-warning">
                {t('record.preview.overlapWarning', { components: inspection.overlaps.map(id => t(ITEMS[id].nameKey)).join(' / ') })}
              </div>}
              {!visibilityOnly && <>
                <div className="inspector-label"><label htmlFor="component-scale">{t('record.preview.size')}</label><b>{Math.round(selectedPlacement.scale * 100)}%</b></div>
                <input id="component-scale" aria-label={t('record.preview.componentSize')} type="range" min="0.5" max="1.75" step="0.05"
                  className="cs2-data-slider"
                  style={{ '--cs2-range-progress': `${((selectedPlacement.scale - 0.5) / 1.25) * 100}%` }}
                  value={selectedPlacement.scale} onChange={e => place(selected, { scale: Number(e.target.value) })} />
                <div className="layout-coord-label">{t('record.preview.layoutCoordinates')}</div>
                <div className="coordinates">{['x', 'y'].map(axis => <label key={axis}>{axis.toUpperCase()}<input aria-label={t('record.preview.coordinate', { axis: axis.toUpperCase() })} type="number" value={inspection?.[axis] ?? 0} onChange={e => place(selected, { [axis]: Number(e.target.value) })} /></label>)}</div>
              </>}
              <button className="inspector-action" onClick={() => place(selected, { hidden: !selectedPlacement.hidden })}>{selectedPlacement.hidden ? <Eye size={15} /> : <EyeOff size={15} />}{selectedPlacement.hidden ? t('record.preview.show') : t('record.preview.hide')}</button>
              <button className="inspector-action" onClick={resetPlacement}><RotateCcw size={15} />{t('record.preview.reset')}</button>
              <button className="inspector-action" onClick={() => writeAnyHud({}, Boolean(savedLayout?.crosshairPreset), savedLayout?.crosshairPreset ? { crosshairPreset: savedLayout.crosshairPreset } : null)}><RotateCcw size={15} />{t('record.preview.resetAll')}</button>
              <SettingsButton variant="primary" icon={Save} busy={layoutSaving}
                className="mt-3 w-full justify-center" disabled={layoutSaving || anyHudSaveDisabled || (embedded && !onSaveAnyHud)} onClick={saveLayout}>
                {layoutSaving ? t('record.preview.saving') : t('record.preview.saveLayout')}
              </SettingsButton>
            </div> : <div className="preview-output-controls" aria-label={t('record.preview.output')}>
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

      <section className="settings-shell" aria-label={t('record.preview.options')}>
        <div className="settings-tabs" role="tablist" aria-label={t('record.preview.categories')}>
          {TABS.map(({ id, labelKey }) => <button key={id} role="tab" id={`tab-${id}`} aria-controls={`panel-${id}`} aria-selected={tab === id} className={tab === id ? 'active' : ''} onClick={() => setTab(id)}>{t(labelKey)}</button>)}
        </div>
        <div className="settings-content original-recording-controls" data-category={tab} role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`}>
          {tab === 'hud' && (
              <div className="crosshair-presets">
                <div className="crosshair-heading"><RecordingOptionHelp label={t('record.preview.crosshair')}>{t('record.preview.crosshairHelp')}</RecordingOptionHelp></div>
                <div className="crosshair-colors" role="radiogroup" aria-label={t('record.preview.crosshairColors')}>
                  <button type="button" role="radio" aria-checked={!chosenCrosshair}
                    onClick={() => writeAnyHud(layout, anyhud, { ...savedLayout, crosshairPreset: null })}>{t('record.preview.game')}</button>
                  {CROSSHAIR_PRESETS.map(preset => <button type="button" key={preset.id} role="radio"
                    aria-checked={chosenCrosshair?.id === preset.id} aria-label={preset.hidden ? t(preset.labelKey) : t('record.preview.colorCrosshair', { color: t(preset.labelKey) })} title={preset.hidden ? t('record.preview.hideCrosshair') : preset.color}
                    onClick={() => writeAnyHud(layout, true, { ...savedLayout, crosshairPreset: preset.id })}>
                    <span className="crosshair-swatch">{preset.hidden ? <span aria-hidden="true" style={{ color: '#FFFFFF' }}>—</span> : <PreviewCrosshair color={preset.color} size={14} />}</span><span>{t(preset.labelKey)}</span>
                  </button>)}
                </div>
              </div>
          )}
          {controls || <ExistingRecordingControls recording={recording} update={updateRecording}
            editingMap={localMap} setEditingMap={setLocalMap} />}
        </div>
      </section>
    </main>
    {!embedded && <footer className="page-footer"><div><span className="draft-dot" /><span>{t('record.preview.draft')}{dirty ? t('record.preview.unsaved') : ''}</span><small>{t('record.preview.localOnly')}</small></div><div><button className="secondary-button" onClick={save}>{t('record.preview.saveSettings')}</button><button className="secondary-button" onClick={() => { setEditingAnyHud(false); try { setDraft(readDraft(localStorage.getItem(STORAGE_KEY))); setDirty(false); setToast(t('record.preview.discarded')); } catch { setToast(t('record.preview.loadFailed')); } }}>{t('record.preview.cancel')}</button><button className="primary-button" disabled title={t('record.preview.previewOnly')}>{t('record.preview.start')}</button></div></footer>}
    {toast && <div className="toast" role="status"><Check size={17} />{toast}</div>}

  </div>;
}
