import React, { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Image, X } from 'lucide-react';
import { useSkyboxResources } from '../../api/skyboxResources.js';
import { isCustomRecordingSkyboxId, recordingSkyboxDisplayName, recordingSkyboxPreviewUrl } from '../../utils/recordingSkybox.js';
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
  const url = recordingSkyboxPreviewUrl(skyboxId, catalog);
  const name = recordingSkyboxDisplayName(skyboxId, catalog.find(item => item.id === skyboxId)?.display_name, t);

  useEffect(() => {
    if (!open) return;
    const element = dialog.current;
    element.showModal();
    return () => { element.close(); trigger.current?.focus(); };
  }, [open]);

  if (!skyboxId || skyboxId === 'default') return null;
  return <>
    <button ref={trigger} className="skybox-preview-trigger" aria-haspopup="dialog" aria-expanded={open}
      onClick={() => { setFailed(false); setOpen(true); }}><Image size={14} />查看天空盒</button>
    {open && createPortal(<dialog ref={dialog} className="skybox-preview-dialog" aria-labelledby={titleId}
      onCancel={event => { event.preventDefault(); setOpen(false); }}
      onKeyDown={event => { if (event.key === 'Escape') event.stopPropagation(); }}
      onClick={event => { if (event.target === event.currentTarget) setOpen(false); }}>
      <div className="skybox-preview-content">
        <header><h2 id={titleId}>天空盒预览 · {name}</h2><button aria-label="关闭天空盒预览" onClick={() => setOpen(false)}><X size={18} /></button></header>
        {url && !failed ? <img src={url} alt={`${name} 天空盒全景预览`} onError={() => setFailed(true)} />
          : <p role="status">{loading ? '正在加载天空盒图片…' : failed ? '天空盒图片加载失败' : '此天空盒暂无预览图片'}</p>}
      </div>
    </dialog>, document.body)}
  </>;
}
