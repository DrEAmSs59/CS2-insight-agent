import { Loader2, Mic, Play, RefreshCw, Settings as SettingsIcon, Sparkles } from "lucide-react";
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

const LINE_KIND_KEYS = { open: "montage.commentaryLineKind_open", call: "montage.commentaryLineKind_call", payoff: "montage.commentaryLineKind_payoff", intro: "montage.commentaryLineKind_intro" };

function lineKindLabel(t, kind) {
  return t(LINE_KIND_KEYS[kind] || LINE_KIND_KEYS.open);
}

function ScriptClipCard({ clip, index, t, disabled, onLineChange, onPlayLine, playingText }) {
  const title = clip.round ? t("montage.commentaryClipTitle", { index: index + 1, round: clip.round }) : t("montage.commentaryClipTitleNoRound", { index: index + 1 });
  const meta = [clip.player, clip.kill_count ? t("montage.commentaryClipKills", { count: clip.kill_count }) : ""].filter(Boolean).join(" · ");
  return (
    <div className="rounded-lg border border-cs2-border-subtle bg-cs2-surface-1/60 p-2.5" data-testid={`montage-commentary-clip-${clip.clip_id}`}>
      <div className="flex items-center justify-between gap-2">
        <p className="truncate text-[11px] font-bold text-cs2-text-secondary">
          {title}
          {meta ? <span className="ml-1.5 font-normal text-cs2-text-muted">{meta}</span> : null}
        </p>
        <span className="shrink-0 rounded px-1.5 py-0.5 text-[10px] font-semibold text-cs2-text-muted ring-1 ring-cs2-border-subtle">
          {t(`montage.commentarySource_${clip.source || "template"}`)}
        </span>
      </div>
      {clip.missing ? (
        <p className="mt-1.5 text-[11px] text-cs2-amber-on-surface">{t("montage.commentaryClipMissing")}</p>
      ) : clip.lines.length === 0 ? (
        <p className="mt-1.5 text-[11px] text-cs2-text-muted">{t("montage.commentaryClipTooShort")}</p>
      ) : (
        <div className="mt-2 space-y-2">
          {clip.lines.map((line, idx) => {
            const over = line.max_chars > 0 && line.text.length > line.max_chars;
            const playing = Boolean(playingText) && playingText === line.text;
            return (
              <div key={`${clip.clip_id}-${line.kind}-${idx}`}>
                <div className="mb-1 flex items-center justify-between gap-2 text-[10px] text-cs2-text-muted">
                  <span>
                    <span className="font-semibold text-cs2-text-secondary">{lineKindLabel(t, line.kind)}</span>
                    <span className="ml-1.5 tabular-nums">{t("montage.commentaryLineTiming", { at: Number(line.at_sec).toFixed(1), window: Number(line.window_sec).toFixed(1) })}</span>
                  </span>
                  <span className={`tabular-nums ${over ? "font-bold text-cs2-amber-on-surface" : ""}`}>
                    {line.text.length}/{line.max_chars}
                  </span>
                </div>
                <div className="flex items-start gap-1.5">
                  <textarea
                    rows={2}
                    value={line.text}
                    disabled={disabled}
                    aria-label={`${title} ${lineKindLabel(t, line.kind)}`}
                    placeholder={t("montage.commentaryLinePlaceholder")}
                    onChange={(e) => onLineChange?.(clip.clip_id, idx, e.target.value)}
                    className="min-h-[40px] w-full resize-y rounded-md border border-cs2-border-subtle bg-cs2-bg-input px-2 py-1.5 text-xs leading-snug text-cs2-text-primary placeholder:text-cs2-text-muted focus:border-cs2-accent focus:outline-none disabled:opacity-50"
                  />
                  <button
                    type="button"
                    disabled={disabled || !line.text.trim()}
                    aria-label={t("montage.commentaryPlayLine")}
                    title={t("montage.commentaryPlayLine")}
                    onClick={() => onPlayLine?.(line.text)}
                    className={`mt-0.5 inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md border text-cs2-text-secondary transition-colors hover:border-cs2-accent hover:text-cs2-accent disabled:cursor-not-allowed disabled:opacity-40 ${playing ? "border-cs2-accent text-cs2-accent" : "border-cs2-border-subtle"}`}
                  >
                    {playing ? <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden /> : <Play className="h-3.5 w-3.5" aria-hidden />}
                  </button>
                </div>
                {over ? <p className="mt-1 text-[10px] text-cs2-amber-on-surface">{t("montage.commentaryLineOverBudget")}</p> : null}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

/**
 * 合辑导出：AI 解说配音选项 + 「先生成解说词」审改面板。
 * `commentary` 形如 { enabled, language, volume, style, duck, freezeTail }，`onChange(patch)` 合并更新。
 * `script` 是 POST /api/montage/commentary/preview 的返回（可带用户改动），为空表示尚未生成。
 */
export function MontageCommentaryPanel({
  commentary,
  onChange,
  ttsConfigured = false,
  onOpenSettings,
  clipCount = 0,
  script = null,
  scriptStale = false,
  generating = false,
  onGenerate,
  onLineChange,
  onPlayLine,
  playingText = "",
}) {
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
  const scriptClips = Array.isArray(script?.clips) ? script.clips : [];
  const canGenerate = enabled && clipCount > 0 && !generating;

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
        <SwitchRow
          label={t("montage.commentaryFreezeTail")}
          hint={t("montage.commentaryFreezeTailHint")}
          checked={value.freezeTail !== false}
          onChange={(v) => onChange?.({ freezeTail: v })}
          disabled={!enabled}
          testId="montage-commentary-freeze-tail"
        />
      </div>

      {/* 先生成解说词：审改、试听，满意再导出 */}
      <div className="mt-3 border-t border-cs2-border-subtle pt-3" data-testid="montage-commentary-script">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <p className="text-xs font-semibold text-cs2-text-secondary">{t("montage.commentaryScriptTitle")}</p>
            <p className="mt-0.5 text-[11px] leading-relaxed text-cs2-text-muted">
              {script
                ? t(script.llm_active ? "montage.commentaryScriptReadyLlm" : "montage.commentaryScriptReadyTemplate")
                : t("montage.commentaryScriptHint")}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {script ? (
              <button
                type="button"
                disabled={!canGenerate}
                onClick={() => onGenerate?.(true)}
                className="inline-flex items-center gap-1 rounded-md border border-cs2-border-subtle px-2 py-1 text-[11px] font-bold text-cs2-text-secondary hover:border-cs2-accent hover:text-cs2-accent disabled:cursor-not-allowed disabled:opacity-40"
                data-testid="montage-commentary-regenerate"
              >
                <RefreshCw className={`h-3 w-3 ${generating ? "animate-spin" : ""}`} aria-hidden />
                {t("montage.commentaryRegenerate")}
              </button>
            ) : (
              <button
                type="button"
                disabled={!canGenerate}
                onClick={() => onGenerate?.(false)}
                className="inline-flex items-center gap-1 rounded-md bg-cs2-accent px-2.5 py-1 text-[11px] font-bold text-cs2-text-on-accent shadow-sm hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40"
                data-testid="montage-commentary-generate"
              >
                {generating ? <Loader2 className="h-3 w-3 animate-spin" aria-hidden /> : <Sparkles className="h-3 w-3" aria-hidden />}
                {generating ? t("montage.commentaryGenerating") : t("montage.commentaryGenerate")}
              </button>
            )}
          </div>
        </div>
        {enabled && clipCount === 0 ? (
          <p className="mt-1.5 text-[11px] text-cs2-text-muted">{t("montage.commentaryScriptNeedClips")}</p>
        ) : null}
        {script && scriptStale ? (
          <p className="mt-1.5 rounded-md border border-cs2-amber-border bg-cs2-amber-surface px-2 py-1 text-[11px] text-cs2-amber-on-surface">{t("montage.commentaryScriptStale")}</p>
        ) : null}
        {script && !script.llm_active ? (
          <p className="mt-1.5 text-[11px] leading-relaxed text-cs2-text-muted">{t("montage.commentaryScriptLlmTip")}</p>
        ) : null}
        {script?.style_pack?.active ? (
          <p className="mt-1.5 text-[11px] text-cs2-text-muted" data-testid="montage-commentary-pack">
            {t("montage.commentaryStylePackActive", { refs: script.style_pack.reference_files ?? 0 })}
          </p>
        ) : null}
        {scriptClips.length > 0 ? (
          <div className="mt-2 space-y-2">
            {scriptClips.map((clip, index) => (
              <ScriptClipCard
                key={clip.clip_id}
                clip={clip}
                index={index}
                t={t}
                disabled={!enabled || generating}
                onLineChange={onLineChange}
                onPlayLine={ttsConfigured ? onPlayLine : undefined}
                playingText={playingText}
              />
            ))}
          </div>
        ) : null}
      </div>
    </div>
  );
}

export default MontageCommentaryPanel;
