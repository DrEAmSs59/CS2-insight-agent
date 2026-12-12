import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { useT } from '../i18n/useT.js';
import { createPortal } from 'react-dom';
import { CircleHelp, X } from 'lucide-react';
import './RecordingOptionHelp.css';

// Clickable help stays outside the scrolling rail and never changes the setting.
export default function RecordingOptionHelp({ label, children }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState({ left: 12, top: 12 });
  const trigger = useRef(null);
  const panel = useRef(null);
  const id = useId();
  const close = () => { setOpen(false); trigger.current?.focus({ preventScroll: true }); };
  useLayoutEffect(() => {
    if (!open) return;
    const reposition = () => {
      const anchor = trigger.current.getBoundingClientRect();
      const labelLeft = trigger.current.parentElement.getBoundingClientRect().left;
      const box = panel.current.getBoundingClientRect();
      setPosition({ left: Math.max(12, Math.min(labelLeft, window.innerWidth - box.width - 12)),
        top: Math.max(12, Math.min(anchor.bottom + 8, window.innerHeight - box.height - 12)) });
    };
    reposition();
    panel.current.focus({ preventScroll: true });
    window.addEventListener('resize', reposition);
    window.addEventListener('scroll', reposition, true);
    return () => {
      window.removeEventListener('resize', reposition);
      window.removeEventListener('scroll', reposition, true);
    };
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const outside = e => { if (!panel.current?.contains(e.target) && !trigger.current?.contains(e.target)) setOpen(false); };
    const escape = e => { if (e.key === 'Escape') { e.stopPropagation(); close(); } };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', escape, true);
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', escape, true); };
  }, [open]);
  return <span className="recording-help-label"><span>{label}</span><button ref={trigger} type="button"
    className="recording-help-trigger" aria-label={t('record.preview.help', { label })} aria-expanded={open} aria-controls={open ? id : undefined}
    onClick={e => { e.preventDefault(); e.stopPropagation(); setOpen(v => !v); }}><CircleHelp size={13} aria-hidden="true" /></button>
    {open && createPortal(<div ref={panel} id={id} role="dialog" aria-label={t('record.preview.help', { label })} tabIndex={-1}
      className="recording-help-popover" style={position} onClick={e => e.stopPropagation()}>
      <header><strong>{label}</strong><button type="button" aria-label={t('record.preview.closeHelp')} onClick={close}><X size={14} /></button></header>
      <div>{children}</div>
    </div>, document.body)}
  </span>;
}
