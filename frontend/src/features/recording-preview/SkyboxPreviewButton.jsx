import React, { useEffect, useId, useRef, useState } from 'react';
import { Image, X } from 'lucide-react';
import { useSkyboxResources } from '../../api/skyboxResources.js';
import { BUILTIN_RECORDING_SKYBOX_IDS, isCustomRecordingSkyboxId, recordingSkyboxDisplayName, recordingSkyboxPreviewUrl } from '../../utils/recordingSkybox.js';
import { useT } from '../../i18n/useT.js';

export default function SkyboxPreviewButton({ skyboxId, resources }) {
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  const trigger = useRef(null);
  const dialog = useRef(null);
  const titleId = useId();
  const t = useT();
  const { items, loading } = useSkyboxResources(open && isCustomRecordingSkyboxId(skyboxId) && resources === undefined);
  const catalog = resources ?? items;
  const inGame = BUILTIN_RECORDING_SKYBOX_IDS.includes(skyboxId);
  const url = inGame
    ? '/recording-preview/skyboxes/' + skyboxId + '.jpg'
    : recordingSkyboxPreviewUrl(skyboxId, catalog);
  const name = recordingSkyboxDisplayName(skyboxId, catalog.find(item => item.id === skyboxId)?.display_name, t);

  useEffect(() => {
    if (!open) return;
    const element = dialog.current;
    // showModal puts the dialog in the top layer while preserving preview theme styles.
    element.showModal();
    return () => { element.close(); trigger.current?.focus(); };
  }, [open]);

  if (!skyboxId || skyboxId === 'default') return null;
  return <>
    <button type="button" ref={trigger} className="skybox-preview-trigger" aria-haspopup="dialog" aria-expanded={open}
      onClick={() => { setFailed(false); setOpen(true); }}><Image size={14} />{t('record.preview.viewSky')}</button>
    {open && <dialog ref={dialog} className="skybox-preview-dialog" aria-labelledby={titleId}
      onCancel={event => { event.preventDefault(); setOpen(false); }}
      onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation(); }}
      onClick={event => { if (event.target === event.currentTarget) setOpen(false); }}>
      <div className="skybox-preview-content">
        <header>
          <Image size={17} aria-hidden="true" />
          <h2 id={titleId}>{t('record.preview.skyTitle', { name })}</h2>
          <button type="button" aria-label={t('record.preview.closeSky')} onClick={() => setOpen(false)}>
            <X size={18} />
          </button>
        </header>
        {url && !failed ? (
          <img src={url} alt={t(inGame ? 'record.preview.inGameSky' : 'record.preview.panorama', { name })}
            onError={() => setFailed(true)} />
        ) : (
          <p role="status">{loading ? t('record.preview.loadingSky') : failed ? t('record.preview.skyFailed') : t('record.preview.skyUnavailable')}</p>
        )}
      </div>
    </dialog>}
  </>;
}
