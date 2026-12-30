import { Mic, Settings as SettingsIcon } from "lucide-react";
import { useT } from "../../i18n/useT.js";
import { COMMENTARY_LANGUAGES, COMMENTARY_STYLES } from "./montageWorkbenchUtils.js";

function SwitchRow({ label, hint, checked, onChange, disabled = false, testId }) {
  return (
    <div className="flex items-center justify-between gap-3 py-1">
      <div className="min-w-0">
        <p className="text-xs font-semibold text-cs2-text-secondary">{label}</p>
        {hint ? <p className="mt-0.5 text-[11px] leading-relaxed text-cs2-text-muted">{hint}</p> : null}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        aria-label={label}
        disabled={disabled}
        data-testid={testId}
        onClick={() => onChange?.(!checked)}
        className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cs2-accent focus-visible:ring-offset-2 focus-visible:ring-offset-cs2-surface-1 disabled:cursor-not-allowed disabled:opacity-40 ${
          checked
            ? "border-cs2-accent bg-cs2-accent"
            : "border-cs2-border-subtle bg-cs2-bg-input shadow-[inset_0_1px_2px_rgba(0,0,0,0.35)]"
        }`}
      >
        <span
          className={`pointer-events-none absolute top-0.5 left-0.5 inline-block h-4 w-4 rounded-full shadow-md ring-1 transition-transform ${
            checked ? "translate-x-5 bg-white ring-white/20" : "translate-x-0 bg-cs2-text-secondary ring-cs2-border-subtle"
          }`}
        />
      </button>
    </div>
  );
}

function ChipGroup({ label, value, options, onChange, disabled = false }) {
  return (
    <div className="flex items-center justify-between gap-3 py-1">
      <p className="text-xs font-semibold text-cs2-text-secondary">{label}</p>
      <div role="radiogroup" aria-label={label} className="inline-flex gap-1 rounded-lg border border-cs2-border-subtle bg-cs2-bg-input p-0.5">
        {options.map((opt) => {
          const active = opt.value === value;
          return (
            <button
              key={opt.value}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={disabled}
              onClick={() => onChange?.(opt.value)}
              className={`rounded-md px-2.5 py-1 text-[11px] font-bold transition-all disabled:cursor-not-allowed disabled:opacity-40 ${
                active ? "bg-cs2-accent text-cs2-text-on-accent shadow-sm" : "text-cs2-text-muted hover:text-cs2-text-secondary"
              }`}
            >
              {opt.label}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/**
 * 合辑导出：AI 解说配音选项。
 * `commentary` 形如 { enabled, language, volume, style, duck }，`onChange(patch)` 合并更新。
 */
export function MontageCommentaryPanel({ commentary, onChange, ttsConfigured = false, onOpenSettings }) {
  const t = useT();
  const value = commentary || {};
  const enabled = Boolean(value.enabled);
  const volumePct = Math.round(Math.max(0, Math.min(2, Number(value.volume ?? 1))) * 100);

  const languageOptions = COMMENTARY_LANGUAGES.map((lang) => ({
    value: lang,
    label: t(`montage.commentaryLang_${lang}`),
  }));
  const styleOptions = COMMENTARY_STYLES.map((style) => ({
    value: style,
    label: t(`montage.commentaryStyle_${style}`),
  }));

  return (
    <div
      className={`rounded-xl border p-3 transition-all ${enabled ? "border-cs2-accent/40 bg-cs2-accent-soft" : "border-dashed border-cs2-border-subtle bg-cs2-surface-1/40"}`}
      data-testid="montage-commentary-panel"
    >
      <div className="flex items-center gap-2">
        <Mic className="h-4 w-4 shrink-0 text-cs2-text-muted" aria-hidden />
        <p className="text-xs font-bold text-cs2-text-secondary">{t("montage.commentaryTitle")}</p>
      </div>
      <p className="mt-1 text-[11px] leading-relaxed text-cs2-text-muted">{t("montage.commentaryHint")}</p>

      <div className="mt-3 space-y-1.5">
        <SwitchRow
          label={t("montage.commentaryEnable")}
          checked={enabled}
          onChange={(v) => onChange?.({ enabled: v })}
          testId="montage-commentary-toggle"
        />

        {enabled && !ttsConfigured ? (
          <div className="rounded-lg border border-cs2-amber-border bg-cs2-amber-surface px-3 py-2 text-[11px] leading-relaxed text-cs2-amber-on-surface">
            <p>{t("montage.commentaryTtsMissing")}</p>
            {onOpenSettings ? (<button
              type="button"
              onClick={() => onOpenSettings()}
              className="mt-1.5 inline-flex items-center gap-1 rounded-md border border-cs2-amber-border px-2 py-1 text-[11px] font-bold hover:bg-cs2-amber-surface/70"
            >
              <SettingsIcon className="h-3 w-3" aria-hidden />
              {t("montage.commentaryOpenSettings")}
            </button>) : null}
          </div>
        ) : null}

        <ChipGroup
          label={t("montage.commentaryLanguage")}
          value={value.language || "auto"}
          options={languageOptions}
          onChange={(lang) => onChange?.({ language: lang })}
          disabled={!enabled}
        />
        <ChipGroup
          label={t("montage.commentaryStyle")}
          value={value.style || "hype"}
          options={styleOptions}
          onChange={(style) => onChange?.({ style })}
          disabled={!enabled}
        />

        <label className="block py-1 text-[11px] text-cs2-text-secondary">
          <span className="mb-1.5 flex items-center justify-between gap-2">
            <span className="text-xs font-semibold">{t("montage.commentaryVolume")}</span>
            <span className="tabular-nums">{volumePct}%</span>
          </span>
          <input
            type="range"
            min="0"
            max="200"
            step="5"
            value={volumePct}
            disabled={!enabled}
            aria-label={t("montage.commentaryVolume")}
            aria-valuetext={`${volumePct}%`}
            onChange={(e) => onChange?.({ volume: Number(e.target.value) / 100 })}
            style={{ "--cs2-range-progress": `${volumePct / 2}%` }}
            className="cs2-data-slider w-full disabled:cursor-not-allowed disabled:opacity-40"
          />
        </label>

        <SwitchRow
          label={t("montage.commentaryDuck")}
          hint={t("montage.commentaryDuckHint")}
          checked={value.duck !== false}
          onChange={(v) => onChange?.({ duck: v })}
          disabled={!enabled}
        />
      </div>
    </div>
  );
}

export default MontageCommentaryPanel;
