// Adapted from ByteDance DeerFlow's ResearchBlock, ResearchActivitiesBlock,
// LoadingAnimation, RainbowText, Card, and Tabs components. See THIRD_PARTY_LICENSES/DEERFLOW-MIT-LICENSE.txt.
// Copyright (c) 2025 Bytedance Ltd. and/or its affiliates

"use client";

import { type CSSProperties, type KeyboardEvent, type RefObject, useEffect, useRef, useState } from "react";
import lottie from "lottie-web";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import searchAnimation from "../../../../assets/animations/Search.json";
import fileCheckAnimation from "../../../../assets/animations/File Check.json";
import gearLoadingAnimation from "../../../../assets/animations/Gear Loading.json";
import successCheckmarkAnimation from "../../../../assets/animations/Success Checkmark.json";
import alertCircleAnimation from "../../../../assets/animations/alert-circle.json";
import type { Message, Run } from "./types";
import { buildModelPreviews, type RunEvent } from "../hooks/runEvents";
import styles from "./ResearchPanel.module.css";
import ReportReader from "./ReportReader";
import ResearchDetails from "./ResearchDetails";
import { nodeLabels, toolLabels } from "./sourceLabels";

type ResearchTab = "report" | "activities" | "details";
const tabs: ResearchTab[] = ["report", "activities", "details"];
import { displayReport, safeRunError } from "./reportDisplay";

type Props = {
  run: Run;
  report?: Message;
  events: RunEvent[];
  open: boolean;
  status: string;
  stage: string;
  active: boolean;
  onClose: () => void;
  closeButtonRef: RefObject<HTMLButtonElement | null>;
};

function safeSourceUrl(value?: string | null) {
  try {
    const url = new URL(value || "");
    return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password ? url.href : undefined;
  } catch {
    return undefined;
  }
}

function subtaskStatus(status: string) {
  if (status === "findings") return "已整理发现";
  if (status === "sources_only") return "已找到来源";
  if (status === "no_evidence") return "暂无证据";
  return status;
}

function textField(data: Record<string, unknown> | undefined, key: string) {
  return data && typeof data[key] === "string" ? data[key] as string : "";
}

function sourceName(source: string) {
  if (source === "web") return "网页资料";
  if (source === "paper") return "学术资料";
  return source;
}

function actionName(action: string) {
  if (action === "research") return "继续研究";
  if (action === "report") return "整理报告";
  return action;
}

function eventHeading(event: RunEvent) {
  const node = textField(event.data, "node");
  const tool = textField(event.data, "tool");
  if (event.kind === "node.started" && node === "visualizer") return "正文已完成，正在生成图解";
  if (event.kind === "node.started") return `${nodeLabels[node] || node || "研究节点"}开始`;
  if (event.kind === "node.completed") return `${nodeLabels[node] || node || "研究节点"}完成`;
  if (event.kind === "tool.started") return `正在${toolLabels[tool] || tool || "调用工具"}`;
  if (event.kind === "tool.completed") return `${toolLabels[tool] || tool || "工具调用"}完成`;
  if (event.kind === "tool.failed") return `${toolLabels[tool] || tool || "工具调用"}失败`;
  if (event.kind === "model.failed") return `${nodeLabels[node] || node || "模型输出"}生成失败`;
  if (event.kind === "report.fallback") return "正在整理已有研究结果";
  return "研究活动";
}

function eventState(event: RunEvent) {
  if (event.kind.endsWith("failed")) return "失败";
  if (event.kind.endsWith("completed")) return "完成";
  if (event.kind.endsWith("started")) return "进行中";
  return "";
}

type ActivityEntry = { event: RunEvent; ending?: RunEvent };

const completedCheckAnimation = {
  ...successCheckmarkAnimation,
  op: 60,
  layers: successCheckmarkAnimation.layers.map(layer => ({ ...layer, op: 60 })),
};
const gearAnimationSegment: [number, number] = [15, 30];

function ActivityLottie({ animationData, mode, segment, visualState }: { animationData: object; mode: "loop" | "complete" | "static"; segment?: [number, number]; visualState?: "success" | "failure" }) {
  const container = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    if (!container.current) return;

    const motionPreference = window.matchMedia("(prefers-reduced-motion: reduce)");
    const animation = lottie.loadAnimation({
      container: container.current,
      renderer: "svg",
      loop: mode === "loop" && !motionPreference.matches,
      autoplay: mode !== "static" && !motionPreference.matches,
      animationData: structuredClone(animationData),
      initialSegment: segment,
    });
    animation.setSpeed(0.8);
    let loaded = false;
    const stopAtFrame = () => {
      const lastFrame = Math.max(0, animation.totalFrames - 1);
      animation.goToAndStop(mode === "complete" ? lastFrame : 0, true);
    };
    const onLoaded = () => {
      loaded = true;
      if (mode === "static" || motionPreference.matches) stopAtFrame();
      else if (mode === "loop") {
        animation.setLoop(true);
        animation.play();
      }
    };
    const onMotionPreferenceChange = () => {
      if (!loaded) return;
      if (motionPreference.matches) stopAtFrame();
      else if (mode === "loop") {
        animation.setLoop(true);
        animation.play();
      }
    };

    animation.addEventListener("DOMLoaded", onLoaded);
    if (mode === "complete") animation.addEventListener("complete", stopAtFrame);
    motionPreference.addEventListener("change", onMotionPreferenceChange);

    return () => {
      animation.removeEventListener("complete", stopAtFrame);
      animation.removeEventListener("DOMLoaded", onLoaded);
      motionPreference.removeEventListener("change", onMotionPreferenceChange);
      animation.destroy();
    };
  }, [animationData, mode, segment]);

  const visualClass = visualState === "success" ? styles.activityLottieSuccess : visualState === "failure" ? styles.activityLottieFailure : "";
  return <span className={`${styles.activityLottie} ${visualClass}`} ref={container} aria-hidden="true" />;
}

function ActivityIcon({ event, complete, failed, playing }: { event: RunEvent; complete: boolean; failed: boolean; playing: boolean }) {
  const node = textField(event.data, "node");
  const tool = textField(event.data, "tool");
  if (complete) return <ActivityLottie animationData={completedCheckAnimation} mode="complete" visualState="success" />;
  if (failed) return <ActivityLottie animationData={alertCircleAnimation} mode="complete" visualState="failure" />;

  const mode = playing ? "loop" : "static";
  if (tool === "read_web_page" || tool === "read_local_markdown" || tool === "collect_evidence" || node === "analyst") {
    return <ActivityLottie animationData={fileCheckAnimation} mode={mode} />;
  }
  if (tool.startsWith("search_") || node === "background_investigator" || node === "researcher") {
    return <ActivityLottie animationData={searchAnimation} mode={mode} />;
  }
  if (["planner", "supervisor"].includes(node)) {
    return <ActivityLottie animationData={gearLoadingAnimation} mode={mode} segment={gearAnimationSegment} />;
  }
  if (node === "reporter") {
    // edit.tsx's original SVG path and motion keyframes are reproduced with stroke and transform animation.
    return <svg className={`${styles.activityPenIcon} ${playing ? styles.activityPenWriting : ""}`} viewBox="0 0 24 24" aria-hidden="true"><path d="M21.378 12.626a1 1 0 0 0-3.004-3.004l-4.01 4.012a2 2 0 0 0-.506.854l-.837 2.87a.5.5 0 0 0 .62.62l2.87-.837a2 2 0 0 0 .854-.506z" /><path className={playing ? styles.activityPenLineWriting : ""} d="M8 18h5" /></svg>;
  }
  return <ActivityLottie animationData={fileCheckAnimation} mode={mode} />;
}

function mergeActivityEvents(events: RunEvent[]) {
  const entries: ActivityEntry[] = [];
  const openNodes = new Map<string, number[]>();
  const openTools = new Map<string, number>();
  for (const event of events) {
    if (event.kind.startsWith("model.")) {
      if (event.kind === "model.failed" && event.data.node !== "dispatcher") entries.push({ event });
      continue;
    }
    const node = textField(event.data, "node");
    if (event.kind === "report.fallback") { entries.push({ event }); continue; }
    if (node === "dispatcher" || event.kind === "dispatch") continue;
    if (event.kind === "node.started") {
      const index = entries.push({ event }) - 1;
      openNodes.set(node, [...(openNodes.get(node) || []), index]);
      continue;
    }
    if (event.kind === "node.completed") {
      const candidates = openNodes.get(node);
      const index = candidates?.pop();
      if (index !== undefined) entries[index].ending = event;
      else entries.push({ event });
      continue;
    }
    if (event.kind === "tool.started") {
      const index = entries.push({ event }) - 1;
      const callId = textField(event.data, "call_id");
      if (callId) openTools.set(callId, index);
      continue;
    }
    if (event.kind === "tool.completed" || event.kind === "tool.failed") {
      const callId = textField(event.data, "call_id");
      const index = callId ? openTools.get(callId) : undefined;
      if (index !== undefined) {
        entries[index].ending = event;
        openTools.delete(callId);
      } else entries.push({ event });
    }
  }
  return entries;
}

function researchRoute(entries: ActivityEntry[]) {
  type Stop = { id: number; label: string; entries: ActivityEntry[]; reason?: string; round?: number };
  const stops: Stop[] = [];
  let round = 0;
  let gap = "";
  for (const entry of entries) {
    const event = entry.ending || entry.event;
    const data = event.data;
    const node = textField(data, "node");
    const planned = event.kind === "node.completed" && node === "planner" && data.action === "research";
    const writing = node === "reporter" && entry.event.kind.startsWith("node.");
    if (!stops.length || planned || writing) {
      const label = planned ? `第 ${++round} 轮研究` : writing ? "整理研究报告" : "背景调查与规划";
      stops.push({id: entry.event.id, label, entries: [], round: planned ? round : undefined,
        reason: planned && round > 1 ? gap || textField(data, "message") : undefined});
      if (planned) gap = "";
    }
    if (node === "analyst" && event.kind === "node.completed")
      gap = data.sufficient === false ? textField(data, "message") : "";
    stops[stops.length - 1].entries.push(entry);
  }
  return stops;
}

export default function ResearchPanel({ run, report, events, open, status, stage, active, onClose, closeButtonRef }: Props) {
  const generatingVisuals = active && (run.stage === "visualizer" || events.some(event => event.kind === "node.started" && event.data.node === "visualizer"));
  const hasReport = !!report?.metadata?.report_id && !generatingVisuals;
  const activityPreviews = buildModelPreviews(events, run.research_mode)
    .filter(preview => (!report?.metadata?.report_id || active) && !(generatingVisuals && preview.node === "reporter"))
    .reduce((latest, preview) => {
      const index = latest.findIndex(item => item.node === preview.node);
      if (index === -1) latest.push(preview);
      else latest[index] = preview;
      return latest;
    }, [] as ReturnType<typeof buildModelPreviews>);
  const reportPreview = activityPreviews.find(preview => preview.node === "reporter");

  const reportTabAvailable = hasReport || !!reportPreview;
  const [tab, setTab] = useState<ResearchTab>(reportTabAvailable ? "report" : "activities");
  const tabWasChosen = useRef(false);
  const [hasEntered, setHasEntered] = useState(false);
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const activityViewport = useRef<HTMLElement>(null);
  const [activityExpanded, setActivityExpanded] = useState<Record<string, boolean>>({});
  const [draftExpanded, setDraftExpanded] = useState<Record<string, boolean>>({});
  const followActivity = useRef(true);
  const reportId = report?.metadata?.report_id;
  const reportTabId = `research-report-tab-${run.id}`;
  const activityTabId = `research-activity-tab-${run.id}`;
  const detailsTabId = "research-details-tab-" + run.id;
  const detailsPanelId = "research-details-panel-" + run.id;
  const reportPanelId = `research-report-panel-${run.id}`;
  const activityPanelId = `research-activity-panel-${run.id}`;

  useEffect(() => {
    tabWasChosen.current = false;
    setActivityExpanded({});
    setDraftExpanded({});
  }, [run.id]);

  useEffect(() => {
    if (!reportTabAvailable && tab === "report") setTab("activities");
    else if (!tabWasChosen.current) setTab(reportTabAvailable ? "report" : "activities");
  }, [run.id, report?.id, reportPreview?.key, hasReport, reportTabAvailable, tab]);

  useEffect(() => {
    if (!open || hasEntered) return;
    let secondFrame = 0;
    const firstFrame = requestAnimationFrame(() => {
      secondFrame = requestAnimationFrame(() => setHasEntered(true));
    });
    return () => {
      cancelAnimationFrame(firstFrame);
      if (secondFrame) cancelAnimationFrame(secondFrame);
    };
  }, [open, hasEntered]);

  useEffect(() => {
    const viewport = activityViewport.current;
    if (!open || tab !== "activities" || !viewport || !followActivity.current) return;
    viewport.scrollTop = viewport.scrollHeight;
  }, [open, tab, run.status, run.stage, run.subtasks, events]);

  const changeTab = (next: ResearchTab) => {
    if (next === "report" && !reportTabAvailable) return;
    tabWasChosen.current = true;
    setTab(next);
  };

  const handleTabKey = (event: KeyboardEvent<HTMLButtonElement>) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const visibleTabs = reportTabAvailable ? tabs : tabs.slice(1);
    const offset = event.key === "ArrowRight" ? 1 : visibleTabs.length - 1;
    const next = visibleTabs[(visibleTabs.indexOf(tab) + offset) % visibleTabs.length];
    changeTab(next);
    requestAnimationFrame(() => tabRefs.current[tabs.indexOf(next)]?.focus());
  };

  const subtasks = run.subtasks || [];
  const timeline = mergeActivityEvents(events);
  const route = researchRoute(timeline);
  const expanded = open && hasEntered;
  const className = `${styles.researchPanel} ${expanded ? styles.researchPanelOpen : styles.researchPanelClosed}`;
  return <aside className={className} aria-label="研究进度" aria-hidden={!open} inert={!open}>
    <div className={styles.researchCard}>
      <div className={styles.cardToolbar}>
        <div className={styles.tabs} style={{ "--active-tab-index": tabs.indexOf(tab) } as CSSProperties} role="tablist" aria-label="研究内容">
          <span className={styles.tabIndicator} aria-hidden="true" />
          <button ref={node => { tabRefs.current[0] = node; }} id={reportTabId} className={`${styles.tab} ${tab === "report" ? styles.tabActive : ""}`} type="button" role="tab" aria-selected={tab === "report"} aria-controls={reportPanelId} tabIndex={tab === "report" ? 0 : -1} disabled={!reportTabAvailable} onClick={() => changeTab("report")} onKeyDown={handleTabKey}>报告</button>
          <button ref={node => { tabRefs.current[1] = node; }} id={activityTabId} className={`${styles.tab} ${tab === "activities" ? styles.tabActive : ""}`} type="button" role="tab" aria-selected={tab === "activities"} aria-controls={activityPanelId} tabIndex={tab === "activities" ? 0 : -1} onClick={() => changeTab("activities")} onKeyDown={handleTabKey}>活动</button>
          <button ref={node => { tabRefs.current[2] = node; }} id={detailsTabId} className={styles.tab + (tab === "details" ? " " + styles.tabActive : "")} type="button" role="tab" aria-selected={tab === "details"} aria-controls={detailsPanelId} tabIndex={tab === "details" ? 0 : -1} onClick={() => changeTab("details")} onKeyDown={handleTabKey}>细节</button>
        </div>
        <button ref={closeButtonRef} className={styles.closeButton} type="button" aria-label="关闭研究面板" onClick={onClose}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg></button>
      </div>

      <section id={reportPanelId} role="tabpanel" aria-labelledby={reportTabId} hidden={tab !== "report"} tabIndex={0} className={`${styles.tabPanel} ${styles.reportPanel}`}>
        {hasReport && report ? <>
          <article className={styles.reportContent}>
            <ReportReader key={report.id} reportId={reportId} sourceContent={report.content} title={run.query} evidence={report.metadata?.evidence}
              content={displayReport(report.content, events.some(event => event.kind === "report.fallback"))}/>
          </article>
          {reportId && <div className={styles.reportDownloads}>
            <a href={`/api/reports/${reportId}/markdown`}>下载研究报告</a>
            <a href={`/api/reports/${reportId}/evidence.csv`}>下载证据表</a>
          </div>}
        </> : reportPreview ? <article className={`${styles.reportContent} ${styles.reportPreview}`}>
          <div className={styles.reportPreviewLabel}>实时草稿 · 未核验</div>
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: ({children}) => <span>{children}</span>, img: () => null }} skipHtml>{reportPreview.text}</ReactMarkdown>
        </article> : <p className={styles.emptyState}>报告生成后会显示在这里。</p>}
      </section>

      <section ref={activityViewport} id={activityPanelId} role="tabpanel" aria-labelledby={activityTabId} hidden={tab !== "activities"} tabIndex={0} onScroll={event => {
        const viewport = event.currentTarget;
        followActivity.current = viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight < 48;
      }} className={`${styles.tabPanel} ${styles.activityPanel}`}>
        <div className={styles.activityStatus} role="status">
          {active && <span className={styles.loadingAnimation} aria-hidden="true"><i /><i /><i /></span>}
          <span className={`${styles.rainbowText} ${active ? styles.rainbowAnimated : ""}`}>{stage || status}</span>
          {status !== stage && <span className={styles.statusLabel}>{status}</span>}
        </div>
        {run.error && <p className={styles.runError}>{safeRunError(run.error).message}</p>}
        {route.length > 0 && <div className={styles.route} aria-label="研究路线"><h3>研究路线</h3>{route.map((stop,index) => {
          const key = "route-" + stop.id;
          const note = subtasks.find(step => step.index === stop.round);
          const expanded = activityExpanded[key] ?? index === route.length - 1;
          return <section key={key} className={styles.routeStop} data-current={index === route.length - 1}>
            <button type="button" className={styles.routeTitle} aria-expanded={expanded}
              onClick={() => setActivityExpanded(previous => ({...previous, [key]: !expanded}))}>
              <strong>{stop.label}</strong><small>{stop.entries.length} 项活动　{expanded ? "−" : "＋"}</small>
            </button>
            {note && <p className={styles.routeSummary}>{note.task}{note.sources && ` · ${note.sources.length} 条来源`}{note.findings && ` · ${note.findings.length} 项发现`}</p>}
            {stop.reason && <p className={styles.followup}>↳ 补充研究 · {stop.reason}</p>}
            {expanded && <ol className={styles.liveActivityList} aria-label="实时研究活动">
          {stop.entries.map(({ event, ending }) => {
            const displayEvent = ending || event;
            const data = { ...event.data, ...(ending?.data || {}) };
            const combinedEvent = { ...displayEvent, data };
            const source = textField(data, "source");
            const action = textField(data, "action");
            const reason = textField(event.data, "reason");
            const query = textField(data, "query");
            const url = safeSourceUrl(textField(data, "url"));
            const title = textField(data, "title");
            const message = textField(data, "message");
            const node = textField(data, "node");
            const sourceRows = Array.isArray(data.sources) ? data.sources : [];
            const seenSourceKeys = new Set<string>();
            if (event.kind === "tool.started") {
              const startedUrl = safeSourceUrl(textField(event.data, "url"));
              const startedTitle = textField(event.data, "title").trim().toLocaleLowerCase();
              if (startedUrl) seenSourceKeys.add(`url:${startedUrl}`);
              if (startedTitle) seenSourceKeys.add(`title:${startedTitle}`);
            }
            const sourceItems = sourceRows.flatMap((value, index) => {
              if (!value || typeof value !== "object") return [];
              const item = value as Record<string, unknown>;
              const sourceTitle = typeof item.title === "string" ? item.title : "研究来源";
              const href = safeSourceUrl(typeof item.url === "string" ? item.url : undefined);
              const sourceKey = href ? `url:${href}` : `title:${sourceTitle.trim().toLocaleLowerCase()}`;
              if (seenSourceKeys.has(sourceKey)) return [];
              seenSourceKeys.add(sourceKey);
              return [{ key: `${event.id}-${index}`, title: sourceTitle, href }];
            });
            const isFailed = displayEvent.kind.endsWith("failed");
            const isComplete = !isFailed && displayEvent.kind.endsWith("completed");
            const activityKey = `${run.id}:${event.id}`;
            const heading = eventHeading(combinedEvent);
            const detailsId = `activity-details-${run.id}-${event.id}`;
            const hasDetails = !!(message || reason || query || title || url || sourceItems.length || (displayEvent.kind === "node.completed" && node === "planner" && (source || action)));
            const isCollapsible = hasDetails && (isComplete || isFailed);
            const isExpanded = isCollapsible && (activityExpanded[activityKey] ?? false);
            return <li key={event.id} className={`${styles.liveActivityItem} ${isFailed ? styles.liveActivityFailed : isComplete ? styles.liveActivityComplete : ""}`}>
              <div className={styles.liveActivityHeading}>
                <span className={styles.liveActivityMark} aria-hidden="true"><ActivityIcon event={event} complete={isComplete} failed={isFailed} playing={active && open && tab === "activities"} /></span>
                {isCollapsible ? <button type="button" className={styles.liveActivityToggle} aria-expanded={isExpanded} aria-controls={isExpanded ? detailsId : undefined} aria-label={`${isExpanded ? "收起" : "展开"}活动：${heading}`} onClick={() => setActivityExpanded(current => ({ ...current, [activityKey]: !isExpanded }))}>
                  <strong>{heading}</strong><small>{isFailed ? "失败" : "完成"}</small><span className={`${styles.liveActivityChevron} ${isExpanded ? styles.liveActivityChevronExpanded : ""}`} aria-hidden="true"><span /></span>
                </button> : <><strong className={active && !isComplete && !isFailed ? styles.liveActivityShimmer : ""}>{heading}</strong><small>{isFailed ? "失败" : isComplete ? "完成" : active ? eventState(event) : "未完成"}</small></>}
              </div>
              {hasDetails && (!isCollapsible || isExpanded) && <div id={detailsId} className={styles.liveActivityDetails}>
              {displayEvent.kind === "node.completed" && node === "planner" && (source || action) && <p className={styles.liveActivityDetail}>{[source && `选择${sourceName(source)}线路`, action && actionName(action)].filter(Boolean).join(" · ")}</p>}
              {message && <p className={isFailed ? styles.liveActivityError : styles.liveActivityDetail}>{message}</p>}
              {event.kind === "tool.started" && reason && <p className={styles.toolReason}>{reason}</p>}
              {query && <p className={styles.liveActivityDetail}>检索词：{query}</p>}
              {title && <p className={styles.liveActivityDetail}>{url ? <a href={url} target="_blank" rel="noopener noreferrer">{title} ↗</a> : title}</p>}
              {url && !title && <p className={styles.liveActivityDetail}><a href={url} target="_blank" rel="noopener noreferrer">正在浏览网页 ↗</a></p>}
              {sourceItems.length > 0 && <ul className={styles.liveActivitySources}>
                {sourceItems.map(item => <li key={item.key}>{item.href ? <a href={item.href} target="_blank" rel="noopener noreferrer">{item.title} ↗</a> : <span>{item.title}</span>}</li>)}
              </ul>}
              </div>}
              {event !== timeline[timeline.length - 1]?.event && <hr />}
            </li>;
          })}
        </ol>}</section>;
        })}</div>}
        {activityPreviews.length > 0 && <section className={styles.liveDrafts} aria-label="模型实时输出">
          {activityPreviews.map(preview => {
            const draftKey = `${run.id}:${preview.key}`;
            const complete = preview.status === "complete";
            const expanded = draftExpanded[draftKey] ?? !complete;
            const title = preview.node === "reporter" ? "报告草稿" : preview.node === "planner" ? "研究计划" : preview.node === "analyst" ? "研究审查" : "研究草稿";
            const draftDetailsId = `draft-details-${run.id}-${preview.key}`;
            return <article className={styles.streamedDraft} key={preview.key}>
              {complete ? <button type="button" className={styles.liveActivityToggle} aria-expanded={expanded} aria-controls={expanded ? draftDetailsId : undefined} onClick={() => setDraftExpanded(current => ({ ...current, [draftKey]: !expanded }))}>
                <strong>{title}</strong><small>实时输出 · 未核验 · 已生成</small><span className={`${styles.liveActivityChevron} ${expanded ? styles.liveActivityChevronExpanded : ""}`} aria-hidden="true"><span /></span>
              </button> : <div className={styles.draftMeta}><strong className={active ? styles.liveActivityShimmer : ""}>{title}</strong><span>实时输出 · 未核验</span></div>}
              {expanded && <div id={draftDetailsId} className={`${styles.reportContent} ${styles.draftBody}`}><ReactMarkdown remarkPlugins={[remarkGfm]} components={{ a: ({children}) => <span>{children}</span>, img: () => null }} skipHtml>{preview.text}</ReactMarkdown></div>}
            </article>;
          })}
        </section>}
        {subtasks.length ? <ol className={styles.activityList}>
          {subtasks.map((step, index) => {
            const key = `subtask:${run.id}:${step.index}`;
            const hasDetails = !!(step.findings?.length || step.sources?.length || step.gap);
            const expanded = hasDetails && (activityExpanded[key] ?? false);
            const detailsId = `subtask-details-${run.id}-${step.index}`;
            return <li className={styles.activityItem} key={`${run.id}-${step.index}`} style={index < 10 ? { animationDelay: `${Math.min(index * .05, .5)}s` } as CSSProperties : undefined}>
              {hasDetails ? <button type="button" className={styles.subtaskToggle} aria-expanded={expanded} aria-controls={expanded ? detailsId : undefined} onClick={() => setActivityExpanded(current => ({ ...current, [key]: !expanded }))}>
                <strong>{step.task}</strong><span className={styles.subtaskStatus}>{subtaskStatus(step.status)}</span><span className={`${styles.liveActivityChevron} ${expanded ? styles.liveActivityChevronExpanded : ""}`} aria-hidden="true"><span /></span>
              </button> : <><h3>{step.task}</h3><span className={styles.subtaskStatus}>{subtaskStatus(step.status)}</span></>}
              {hasDetails && expanded && <div id={detailsId} className={styles.subtaskDetails}>
                {step.findings?.map((finding, findingIndex) => <p key={`${step.index}-finding-${findingIndex}`}>{finding.text}{finding.citations.length ? ` ${finding.citations.map(id => `[${id}]`).join(" ")}` : ""}</p>)}
                {step.sources?.length > 0 && <ul className={styles.sourceChips}>
                  {step.sources.map((source, sourceIndex) => {
                    const href = safeSourceUrl(source.original_url);
                    return <li className={styles.sourceChip} key={`${step.index}-${source.id}`} style={sourceIndex < 6 ? { animationDelay: `${Math.min(sourceIndex * .05, .3)}s` } : undefined}>
                      {href ? <a href={href} target="_blank" rel="noopener noreferrer">{source.title || source.id}</a> : <span>{source.title || source.id}</span>}
                    </li>;
                  })}
                </ul>}
                {step.gap && <p className={styles.gapText}>{step.gap}</p>}
              </div>}
              {index !== subtasks.length - 1 && <hr />}
            </li>;
          })}
        </ol> : timeline.length === 0 && activityPreviews.length === 0 ? <p className={styles.emptyState}>当前任务暂未返回研究活动。</p> : null}
      </section>

      <section id={detailsPanelId} role="tabpanel" aria-labelledby={detailsTabId} hidden={tab !== "details"} tabIndex={0} className={styles.tabPanel}>
        <ResearchDetails runId={run.id} enabled={open && tab === "details"} active={active} hideReporterOutput={generatingVisuals} />
      </section>
    </div>
  </aside>;
}
