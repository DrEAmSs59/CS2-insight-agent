import { ExternalLink, X } from 'lucide-react';
import { desktopBridge } from '../desktop/desktopBridge.js';
import { useLocaleStore } from '../i18n/localeStore.js';
import { useT } from '../i18n/useT';

const PATREON_URL = "https://www.patreon.com/CS2insightagent";

export function SponsorOptions() {
  const t = useT();
  const en = useLocaleStore((state) => state.effectiveLocale === "en");
  if (en) {
    return (
      <a
        href={PATREON_URL}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-flex items-center gap-1.5 text-xs font-medium text-cs2-accent hover:underline"
        onClick={(event) => {
          if (!desktopBridge?.openExternal) return;
          event.preventDefault();
          void desktopBridge.openExternal(PATREON_URL);
        }}
      >
        Patreon <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
      </a>
    );
  }
  return (
    <div className="grid w-full grid-cols-2 items-start gap-6">
      {[
        { file: "wx.jpg", labelKey: "settings.sponsorWx", width: 1152, height: 1152 },
        { file: "ali.jpg", labelKey: "settings.sponsorAli", width: 1170, height: 1393 },
      ].map(({ file, labelKey, width, height }) => (
        <figure key={file} className="min-w-0 text-center">
          <img src={`${import.meta.env.BASE_URL}asset/${file}`} alt={t(labelKey)} width={width} height={height} loading="lazy" className="mx-auto block h-auto w-full max-w-sm rounded-lg border border-cs2-border" />
          <figcaption className="mt-2 text-xs text-cs2-text-muted">{t(labelKey)}</figcaption>
        </figure>
      ))}
    </div>
  );
}

export default function SponsorModal({ onClose }) {
  const t = useT();

  const handleBackdropClick = (e) => {
    // 只有点击背景层（不是模态框内容）才关闭
    if (e.target === e.currentTarget) {
      onClose();
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm"
      onClick={handleBackdropClick}
    >
      <div className="relative w-full max-w-md rounded-xl border border-cs2-border bg-cs2-bg-card p-6 shadow-xl">
        <button
          type="button"
          onClick={onClose}
          className="absolute right-4 top-4 text-cs2-text-muted hover:text-cs2-text-primary transition-colors"
          aria-label={t("common.close")}
        >
          <X className="h-5 w-5" />
        </button>
        <h3 className="text-lg font-bold text-cs2-text-primary">
          {t("settings.sponsorTitle")}
        </h3>
        <p className="mt-2 text-xs text-cs2-text-muted">
          {t("settings.sponsorDesc")}
        </p>
        <div className="mt-4 flex justify-center">
          <SponsorOptions />
        </div>
      </div>
    </div>
  );
}
