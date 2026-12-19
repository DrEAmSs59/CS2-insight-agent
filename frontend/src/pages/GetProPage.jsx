import { useState } from "react";
import { Check, Clapperboard, Copy, Gem, Layers3, Timer, Zap } from "lucide-react";
import { desktopBridge } from "../desktop/desktopBridge";
import { useLocaleStore } from "../i18n/localeStore";
import "./GetProPage.css";

const INTERNATIONAL_SITE = "https://ciacut.win/";
const PATREON_JOIN = "https://www.patreon.com/17293324/join";
const QQ_GROUPS = [
  ["1群", "1078028719"],
  ["2群", "1042360781"],
];

function ChinaOffer() {
  const [copyStatus, setCopyStatus] = useState("");
  const copyGroupNumber = async (number) => {
    setCopyStatus("");
    try {
      if (desktopBridge?.writeClipboardText) await desktopBridge.writeClipboardText(number);
      else await navigator.clipboard.writeText(number);
      setCopyStatus(`已复制群号 ${number}`);
    } catch {
      setCopyStatus("复制群号失败，请重试。");
    }
  };
  return (
    <>
      <div className="pro-price"><small>¥</small>6.99<span>/ 30 天</span></div>
      <p className="pro-terms">激活后计时 · 不自动扣款。</p>
      <p className="pro-terms">一台电脑、一个激活码、一个邮箱互相绑定。</p>
      <p className="pro-terms">若有疑问，请加 QQ 群。</p>
      <ul className="pro-qq-groups">
        {QQ_GROUPS.map(([label, number]) => (
          <li key={number}>
            <span>{label}</span>
            <button
              type="button"
              className="pro-qq-copy"
              aria-label={`复制 QQ 群号 ${number}`}
              title="复制群号"
              onClick={() => void copyGroupNumber(number)}
            >
              {number}
              <Copy size={12} aria-hidden="true" />
            </button>
          </li>
        ))}
      </ul>
      <p className="pro-copy-status" role="status">{copyStatus}</p>
    </>
  );
}

export default function GetProPage() {
  const locale = useLocaleStore((state) => state.effectiveLocale);
  const en = locale === "en";
  const [failedLocale, setFailedLocale] = useState(null);
  const copy = (zh, english) => (en ? english : zh);
  const openSite = async (event) => {
    event.preventDefault();
    const url = event.currentTarget.href;
    setFailedLocale(null);
    try {
      if (desktopBridge) await desktopBridge.openExternal(url);
      else window.open(url, "_blank", "noopener,noreferrer");
    } catch {
      setFailedLocale(locale);
    }
  };
  const features = [
    [Layers3, copy("为地图换一种质感", "A new look for every scene"), copy("更多地图材质/滤镜，搭配场景与镜头风格。", "More map materials and filters to match your scene and camera style."), "materials"],
    [Zap, copy("让天气参与叙事", "Let the weather tell a story"), copy("闪电暴雨、漫天飞雪等效果，为关键时刻增加氛围。", "Lightning storms, snowfall and other effects add atmosphere to key moments."), "weather"],
    [Gem, copy("把饰品细节做到位", "Make the details yours"), copy("饰品更名、自定义贴纸与挂件，让高级饰品点缀你的高光。", "Custom names, stickers and charms let premium items dress your highlights."), "cosmetics"],
    [Timer, copy("录制跟上创作节奏", "Keep recording moving"), copy("兼容 HLAE 倍速录制，衔接视频制作流程。", "HLAE speed recording compatibility for your video workflow."), "recording"],
    [
      Clapperboard,
      copy("一键自动运镜", "One-click camera movement"),
      copy("从此高光运镜再无门槛", "Create camera moves for your highlights with no learning curve"),
      "camera",
      copy("2026年11月底发布自动运镜", "Automatic camera movement launches in late November 2026"),
    ],
  ];

  return (
    <div className="insight-pro-page">
      <div className="pro-offer">
        <div className="pro-page-heading">
          <span className="pro-eyebrow">INSIGHT / PRO</span>
          <h1>{copy("获取 Pro 版本", "Get Pro")}</h1>
        </div>
        <div className="pro-intro">
          <aside className="pro-price-card">
            <span className="pro-plan-name">INSIGHT AGENT <b>PRO</b></span>
            {en ? (
              <>
                <div className="pro-price"><small>$</small>7.99 <span>USD / month</span></div>
                <p className="pro-terms">Your membership renews monthly. Manage billing or cancel renewal on Patreon.</p>
                <p className="pro-terms">One activation key covers one computer. Renewals apply automatically on that computer.</p>
              </>
            ) : <ChinaOffer />}
          </aside>
          <article className="pro-details">
            <h2>{copy("三步开始 Pro", "Start in three steps")}</h2>
            <ol className="pro-steps">
              <li>
                <span>1</span>
                <div>
                  {en ? (
                    <a href={PATREON_JOIN} onClick={openSite}>Subscribe on Patreon</a>
                  ) : (
                    <>进入 <a href="https://ciacut.cc/" onClick={openSite}>ciacut.cc</a> 官网，使用支付宝或微信自助付款</>
                  )}
                </div>
              </li>
              <li>
                <span>2</span>
                {en ? (
                  <div>Download Pro for Windows from <a href={INTERNATIONAL_SITE} onClick={openSite}>ciacut.win</a>.</div>
                ) : "下载 Pro 版本客户端"}
              </li>
              <li>
                <span>3</span>
                {en ? (
                  <div>
                    <a href={`${INTERNATIONAL_SITE}activate`} onClick={openSite}>Get your activation key</a> with the Patreon account you used to subscribe.
                    Enter the key and your verified Patreon email in Pro.
                  </div>
                ) : "领取激活码，绑定当前电脑。一台电脑、一个激活码、一个邮箱互相绑定。"}
              </li>
            </ol>
          </article>
        </div>
        <section aria-label={copy("Pro 功能与免费版说明", "Pro features and Free edition details")} className="pro-features">
          {features.map(([Icon, title, detail, key, releaseNote], index) => (
            <article className={`pro-feature pro-feature--${key}`} key={key}>
              <div className="pro-feature-top"><Icon size={20} /><span>0{index + 1}</span></div>
              <h3>{title}</h3>
              <p>{detail}</p>
              {releaseNote && <p className="pro-release-note">{releaseNote}</p>}
            </article>
          ))}
          <article className="pro-details">
            <h2>{copy("免费版，依然完整保留。", "Free stays free.")}</h2>
            <p>{copy("免费版继续免费下载、免费使用。Pro 使用独立安装包，两版可以同时安装，并共用数据。", "Free remains free to download and use. Pro has its own installer. The two editions can be installed together and share your data.")}</p>
            <ul>
              {[
                copy("已有 Demo、录制成果与配置继续保留", "Keep existing demos, recordings and settings"),
                copy("Pro 到期暂停付费能力，不删除你的作品", "Expiration pauses paid features, never deletes your work"),
                copy("具体支持地图与 HLAE 版本以发布说明为准", "Supported maps and HLAE versions are listed in release notes"),
              ].map((item) => <li key={item}><Check size={15} />{item}</li>)}
            </ul>
          </article>
        </section>
        {failedLocale === locale && (
          <p role="alert" className="pro-error">{copy("暂时无法打开链接，请稍后重试。", "Unable to open the link. Please try again.")}</p>
        )}
      </div>
    </div>
  );
}
