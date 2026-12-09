from __future__ import annotations

from html import escape
from urllib.parse import quote

from core import dump, https
from media import timecode


def external_link(url, label):
    return f'<a href="{escape(url, quote=True)}" rel="noreferrer">{escape(label)}</a>' if https(url) else ""


def label_window(window):
    return " – ".join(timecode(t) for t in window) if window else "待定位"


def write_reports(out, plan, groups, summary):
    manifest = {"schema_version": 1, "mode": plan.get("mode", "A"), "profile": plan["profile"],
                "summary": summary, "segments": groups}
    dump(out / "manifest.json", manifest)
    story = ["# 分镜与素材需求"]
    report = ["# 素材检索结果", "", f"保留 {summary['qualified_count']} 个已核验候选，生成 {summary['clip_count']} 个片段。",
              "", "来源线索与批准使用的片段分别列于对应需求下。"]
    cards = []
    for group in groups:
        seg = group["segment"]
        heading = f"{seg['id']} · {seg['brief']}"
        story.extend(["", "## " + heading, "", seg.get("script", ""),
                      "", "必要条件：" + "；".join(seg.get("hard", [])),
                      "", "偏好：" + "；".join(seg.get("preferences", []))])
        report.extend(["", "## " + heading, "", group["status"], ""])
        cards.append(f"<section><h2>{escape(heading)}</h2><p>{escape(group['status'])}</p>")
        for c in [*group["qualified"], *group["leads"]]:
            title = escape(c["title"])
            url = c["source_url"]
            link = f'<a href="{escape(url, quote=True)}" rel="noreferrer">{title}</a>' if https(url) else title
            start = c.get("window") or ([c["start_hint"], c["end_hint"]] if c.get("end_hint") is not None and c.get("start_hint") is not None else None)
            timing = label_window(start)
            if not start and c.get("start_hint") is not None:
                timing = timecode(c["start_hint"]) + " 起点线索"
            description = c.get("visual_description") or c.get("description") or ""
            transcript = c.get("spoken_text") or c.get("snippet") or ""
            rights = c.get("rights_note", "")
            status = c["status"]
            reason = c.get("reason") or ""
            details = f"{status} · {c['provider']} · {timing}"
            details += f" · {c['date']}" if c.get("date") else ""
            if c.get("resolution"):
                details += " · " + "×".join(str(x) for x in c["resolution"])
            origin_links = " · ".join(filter(None, [
                external_link(c.get("license_url"), c.get("license_label") or "授权条款"),
                external_link(c.get("evidence_url"), "来源证据") if c.get("evidence_url") != url else "",
                external_link(c.get("source_evidence"), "核验记录"),
            ]))
            report.append(f"- {c['title']} · {details}" + (f" · {url}" if https(url) else ""))
            if reason or rights:
                report.append(f"  {reason} {rights}".rstrip())
            poster = f' poster="{quote(c["thumbnail"])}"' if c.get("thumbnail") else ""
            track = f'<track kind="captions" src="{quote(c["subtitle"])}" label="字幕" default>' if c.get("subtitle") else ""
            video = f'<video controls preload="none"{poster} src="{quote(c["clip"])}">{track}</video>' if c.get("clip") else ""
            score = f" · {c['score']:.1f}/100" if c.get("score") is not None else ""
            cards.append(f'<article><h3>{link}</h3><p>{escape(details + score)}</p>{video}'
                         f'<p>{escape(description)}</p><p>{escape(c.get("mood_evidence") or "")}</p>'
                         f'<p>{escape(transcript)}</p><p>{escape(reason)}</p>'
                         f'<small>{escape(rights)} {escape(c.get("credit") or "")} {origin_links}</small></article>')
        cards.append("</section>")
    (out / "storyboard.md").write_text("\n".join(story) + "\n", encoding="utf-8")
    (out / "material_report.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    page = """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>视频素材预览</title><style>
*{box-sizing:border-box}body{background:#f3f1ec;color:#202421;font:1rem/1.55 system-ui,sans-serif;margin:0}
main{max-width:1120px;margin:auto;padding:32px 24px}h1{font-size:2.2rem}section{margin:40px 0}article{
background:white;border:1px solid #deded8;padding:18px;margin:12px 0;border-radius:8px;overflow-wrap:anywhere}
video{display:block;width:min(100%,680px);max-height:420px;background:#161616}a{color:#14584a}h3{margin:0}small{display:block}
</style><main><h1>视频素材预览</h1>""" + "\n".join(cards) + "</main></html>"
    (out / "previews.html").write_text(page, encoding="utf-8")
