import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Pencil } from "lucide-react";
import API from "../../api/api";
import Button from "../../components/ui/Button";
import Modal from "../../components/ui/Modal";
import { useT } from "../../i18n/useT.js";

function DemoRemarkEditor({ demo, onClose, refreshLibrary }) {
  const t = useT();
  const [draft, setDraft] = useState(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const url = `/demos/${demo.id}/remark`;

  useEffect(() => {
    const request = new AbortController();
    API.get(url, { signal: request.signal }).then(({ data }) => {
      if (!request.signal.aborted) setDraft(data.remark);
    }).catch(() => {
      if (!request.signal.aborted) setError("match.remarkLoadFailed");
    });
    return () => request.abort();
  }, [url]);

  async function save() {
    setSaving(true);
    setError("");
    try {
      await API.patch(url, { remark: draft });
    } catch {
      setError("app.saveFailed");
      setSaving(false);
      return;
    }
    void refreshLibrary(undefined, { manageLoading: false });
    onClose();
  }

  return createPortal(
    <Modal open onClose={onClose} closable={!saving} title={t("match.btnRemark")} ariaLabel={t("match.btnRemark")}
      subtitle={demo.filename} maxWidth="max-w-md" fillHeight={false}
      footer={<div className="flex justify-end gap-2">
        <Button variant="secondary" size="sm" disabled={saving} onClick={onClose}>{t("match.remarkCancel")}</Button>
        <Button size="sm" disabled={draft === null || saving} onClick={save}>{t("match.remarkSave")}</Button>
      </div>}>
      <div className="space-y-2 px-5 py-4">
        {draft !== null ? (
          <textarea autoFocus aria-label={t("match.btnRemark")} placeholder={t("match.remarkPlaceholder")}
            rows={4} maxLength={2000} disabled={saving} value={draft} onChange={(event) => setDraft(event.target.value)}
            className="w-full rounded-md border border-cs2-border bg-cs2-bg-input p-2 text-sm text-cs2-text-primary focus:border-cs2-accent" />
        ) : !error && <p role="status" className="text-sm text-cs2-text-muted">{t("library.loading")}</p>}
        {error && <p role="alert" className="text-sm text-cs2-rose-on-surface">{t(error)}</p>}
      </div>
    </Modal>,
    document.body,
  );
}

export default function DemoRemarkButton({ demo, refreshLibrary }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  return <>
    <Button variant="secondary" size="sm" onClick={() => setOpen(true)}>
      <Pencil className="h-3.5 w-3.5" />{t("match.btnRemark")}
    </Button>
    {open && <DemoRemarkEditor demo={demo} refreshLibrary={refreshLibrary} onClose={() => setOpen(false)} />}
  </>;
}
