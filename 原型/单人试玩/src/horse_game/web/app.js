"use strict";

const byId = (id) => document.getElementById(id);
const list = (value) => Array.isArray(value) ? value : [];
const number = (value, fallback = 0) => Number.isFinite(Number(value)) ? Number(value) : fallback;
const humanId = () => state?.human_id || "p0";
const horseId = (horse) => horse?.id ?? horse?.pid ?? horse?.player_id;
const cardId = (card) => card?.card_id ?? card?.id;
const cardUid = (card) => card?.uid;
const cardKind = (card) => card?.kind ?? card?.type ?? "";
const asText = (value) => typeof value === "string" ? value : value?.message || value?.label || String(value ?? "");
const horseName = (horse) => horse?.name || horse?.role_name || horseId(horse) || "赛马";
const isRival = (horse) => state?.rivals && !horse.pacer && horseId(horse) !== humanId();
const runnerLabel = (horse) => state?.rivals && horseId(horse) !== humanId() ? horseNumber(horse) + " 号 · " + horseName(horse) : horseName(horse);
const tableName = () => state?.rivals ? "牌手对战" : state?.role_trial ? "角色手测" : "单人试玩";
const horseTactic = (horse) => horse.pacer ? state?.pacer_tactics?.[horse.style] : undefined;
const cardName = (card) => card?.name || cardId(card) || "卡牌";
const myHorse = () => list(state?.horses).find((horse) => horseId(horse) === humanId());
const activeHorseId = () => state?.phase === "cleanup" ? humanId() : state?.current_actor;
const make = (tag, text, className) => {
  const elem = document.createElement(tag);
  if (text !== undefined) elem.textContent = text;
  if (className) elem.className = className;
  return elem;
};
const svg = (tag, attributes, text) => {
  const elem = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) elem.setAttribute(name, value);
  if (text !== undefined) elem.textContent = text;
  return elem;
};

const steps = [
  ["setup", "选角"],
  ["training", "养成"],
  ["skill_draft", "竞技场选技"],
  ["cover", "盖牌"],
  ["plan", "规划与行动"],
  ["cleanup", "个人结果"],
  ["discard", "弃补牌"],
  ["round_end", "轮末"],
  ["finished", "完赛"],
];
const guides = {
  setup: "选一匹马，再决定陪跑练习模式。留空随机种子也可以开始。",
  training: "每次选择当前事件的一项成长。学习时还要锁定一个技能。",
  skill_draft: "每轮从两张技能里选一张。三轮选完后，把三张技能洗入你的牌组，再抽起手牌。",
  cover: "点手牌盖出候选。可以先准备几种跑法，轮到自己再选真正执行的牌。",
  plan: "先选执行牌，再安排换线、根性和技能。预览会计算存耐回复、并道费用和骰数，承诺后才掷骰。",
  cleanup: "查看你刚才的骰子和落位。若有删牌凭证，可以在这时兑现，之后再让后手电脑行动。",
  discard: "自由点选要弃的手牌。确认后从自己的牌库补到八张。",
  round_end: "检查全员的落位、场地结算和比赛记录，再进入下一轮。",
  finished: "第十八轮的行动和场地都已结算。马鼻最靠前者获胜，并排记并列。",
};
const colours = [
  "#1761a8", "#a54828", "#74418e", "#246b50", "#9e3257", "#645234", "#385f76",
  "#567026", "#4b469a", "#925716", "#795048", "#006b71", "#4e5632",
];
const curveBandShades = ["#edf4ef", "#eff2e9", "#f0f0e7", "#f2eee4", "#f4ece2", "#f6e9df"];
const tacticShapes = {
  escape: ["polygon", { points: "6,1 11,10 1,10" }],
  front: ["rect", { x: 1.5, y: 1.5, width: 9, height: 9 }],
  stalk: ["polygon", { points: "6,0.5 11.5,6 6,11.5 0.5,6" }],
  close: ["circle", { cx: 6, cy: 6, r: 4.75 }],
};
const kindNames = {
  speed: "速度", lane: "换线", move: "换线", switch: "换线", lane_change: "换线",
  rest: "存耐", recovery: "存耐", retreat: "存耐", recover: "存耐",
  tolerance: "耐受", shield: "耐受", buffer: "耐受",
  skill: "技能", speed_card: "速度", stamina: "存耐",
};
const defaultMeeting = {
  course_name: "荃湾竞马场", race_name: "荃湾春季锦标", surface: "草地", distance_m: 1800,
  direction_label: "左周（逆时针）", season: "春", weather: "晴", going: "稍重",
  track_note: "雨后放晴，部分内栏仍湿软",
};
let state = null;
let draft = newDraft();
let decisionKey = "";
let inFlight = false;
let downloadingLog = false;
let setupVisible = false;
let preview = null;
let previewPlan = null;
let previewTimer = null;
let previewController = null;
let previewIsCurrent = false;
let previewEpoch = 0;

const guidancePreference = "horse-game.show-guidance";
const phaseHelpTopics = {
  setup: "training", training: "training", skill_draft: "draft", cover: "planning",
  plan: "planning", cleanup: "penalty", discard: "piles", round_end: "terrain", finished: "win",
};
let guidanceEnabled = true;
let activeHelp = null;
let hoveredHelpTrigger = null;
let helpPopupHovered = false;
let dismissedHelpTrigger = null;
let helpCloseTimer;
let helpObserver;
let rulesReturnFocus;

function helpTopics() {
  return list(globalThis.HorseHelp?.topics);
}

function helpTopic(id) {
  return helpTopics().find((topic) => topic.id === id);
}

function configureHelpTrigger(trigger, id) {
  if (!trigger) return;
  const topic = helpTopic(id);
  if (activeHelp?.trigger === trigger && trigger.dataset.helpTopic !== id) closeContextHelp();
  trigger.hidden = !topic;
  if (!topic) {
    delete trigger.dataset.helpTopic;
    return;
  }
  trigger.dataset.helpTopic = id;
  trigger.setAttribute("aria-label", "查看引导：" + topic.title);
  trigger.setAttribute("aria-controls", "context-help");
  trigger.setAttribute("aria-expanded", String(activeHelp?.trigger === trigger));
}

function withHelp(element, topicId) {
  if (!helpTopic(topicId)) return element;
  const wrap = make("div", undefined, "help-heading");
  const trigger = make("button", "?", "hint-trigger");
  trigger.type = "button";
  configureHelpTrigger(trigger, topicId);
  wrap.append(element, trigger);
  return wrap;
}

function helpPopupPosition(anchor, popup, viewport, controls) {
  const gap = 8;
  const edge = 8;
  const avoid = [anchor, ...controls];
  const candidates = [
    [anchor.right + gap, anchor.top], [anchor.left - gap - popup.width, anchor.top],
    [anchor.left, anchor.bottom + gap], [anchor.left, anchor.top - gap - popup.height],
  ];
  let best = null;
  for (const [rawLeft, rawTop] of candidates) {
    const left = Math.max(edge, Math.min(rawLeft, viewport.width - popup.width - edge));
    const top = Math.max(edge, Math.min(rawTop, viewport.height - popup.height - edge));
    const overlap = avoid.reduce((total, rect) => (
      total + Math.max(0, Math.min(left + popup.width, rect.right) - Math.max(left, rect.left))
        * Math.max(0, Math.min(top + popup.height, rect.bottom) - Math.max(top, rect.top))
    ), 0);
    const displacement = Math.abs(left - rawLeft) + Math.abs(top - rawTop);
    if (!best || overlap < best.overlap || (overlap === best.overlap && displacement < best.displacement)) {
      best = { left, top, overlap, displacement };
    }
  }
  return best;
}

function positionContextHelp() {
  if (!activeHelp) return;
  const { trigger } = activeHelp;
  if (!trigger.isConnected || !trigger.getClientRects().length) {
    closeContextHelp();
    return;
  }
  const viewport = { width: document.documentElement.clientWidth, height: document.documentElement.clientHeight };
  const anchor = trigger.getBoundingClientRect();
  if (anchor.bottom <= 0 || anchor.top >= viewport.height || anchor.right <= 0 || anchor.left >= viewport.width) {
    closeContextHelp();
    return;
  }
  const panel = byId("context-help");
  const controls = [...document.querySelectorAll("button.primary")]
    .map((button) => button.getBoundingClientRect()).filter((rect) => rect.width && rect.height);
  const spot = helpPopupPosition(anchor, { width: panel.offsetWidth, height: panel.offsetHeight }, viewport, controls);
  panel.style.left = spot.left + "px";
  panel.style.top = spot.top + "px";
}

function closeContextHelp(restoreFocus = false) {
  if (!activeHelp) return;
  const trigger = activeHelp.trigger;
  activeHelp = null;
  helpPopupHovered = false;
  clearTimeout(helpCloseTimer);
  helpObserver?.disconnect();
  byId("context-help").hidden = true;
  trigger.setAttribute("aria-expanded", "false");
  trigger.removeAttribute("aria-describedby");
  delete trigger.dataset.pinned;
  if (restoreFocus && trigger.isConnected) {
    dismissedHelpTrigger = trigger;
    trigger.focus({ preventScroll: true });
  }
}

function openContextHelp(trigger, pinned = false) {
  if (!guidanceEnabled || !trigger?.dataset.helpTopic || trigger.hidden) return;
  if (!pinned && (trigger === dismissedHelpTrigger || (activeHelp?.pinned && activeHelp.trigger !== trigger))) return;
  clearTimeout(helpCloseTimer);
  if (activeHelp?.trigger === trigger && !pinned) return;
  const topic = helpTopic(trigger.dataset.helpTopic);
  if (!topic) return;
  closeContextHelp();
  if (pinned) dismissedHelpTrigger = null;
  activeHelp = { trigger, topic, pinned };
  trigger.setAttribute("aria-expanded", "true");
  trigger.setAttribute("aria-describedby", "context-help-text");
  if (pinned) trigger.dataset.pinned = "true";
  byId("context-help-title").textContent = topic.title;
  byId("context-help-text").textContent = topic.summary;
  byId("context-help").hidden = false;
  helpObserver?.observe(document.querySelector("main"), { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
  positionContextHelp();
}

function queueContextHelpClose() {
  clearTimeout(helpCloseTimer);
  if (!activeHelp || activeHelp.pinned) return;
  helpCloseTimer = setTimeout(() => {
    if (!activeHelp || activeHelp.pinned) return;
    const anchor = activeHelp.trigger;
    const focused = document.activeElement;
    if (hoveredHelpTrigger !== anchor && !helpPopupHovered && focused !== anchor && !byId("context-help").contains(focused)) {
      closeContextHelp();
    }
  }, 160);
}

function setGuidance(enabled) {
  guidanceEnabled = enabled;
  byId("show-guidance").checked = guidanceEnabled;
  document.body.classList.toggle("guidance-disabled", !guidanceEnabled);
  if (!guidanceEnabled) closeContextHelp();
}

function buildRulesHelp() {
  const groups = new Map();
  for (const topic of helpTopics()) {
    const group = topic.group || "比赛规则";
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(topic);
  }
  const index = byId("rules-index");
  const content = byId("rules-topics");
  for (const [position, [name, topics]] of [...groups].entries()) {
    const section = make("section", undefined, "rules-group");
    const heading = make("h3", name);
    heading.id = "rules-group-" + position;
    heading.tabIndex = -1;
    const link = make("a", name);
    link.href = "#" + heading.id;
    link.addEventListener("click", (event) => {
      event.preventDefault();
      heading.scrollIntoView({ block: "start" });
      heading.focus({ preventScroll: true });
    });
    index.append(link);
    section.append(heading);
    for (const topic of topics) {
      const details = make("details");
      details.id = "rule-" + topic.id;
      details.append(make("summary", topic.title));
      const paragraphs = list(topic.paragraphs);
      for (const paragraph of paragraphs.length ? paragraphs : [topic.summary]) {
        details.append(make("p", paragraph));
      }
      section.append(details);
    }
    content.append(section);
  }
  index.hidden = groups.size < 2;
  if (!groups.size) content.append(make("p", "暂时无法读取规则说明。", "muted"));
}

function openRules(topicId = null) {
  rulesReturnFocus = topicId ? activeHelp?.trigger : null;
  closeContextHelp();
  const dialog = byId("rules");
  dialog.showModal();
  const details = topicId ? byId("rule-" + topicId) : null;
  if (!details) {
    dialog.scrollTop = 0;
    return;
  }
  details.open = true;
  details.scrollIntoView({ block: "start" });
  details.querySelector("summary").focus({ preventScroll: true });
}

function initHelp() {
  let enabled = true;
  try {
    enabled = localStorage.getItem(guidancePreference) !== "off";
  } catch {
    // Guidance is available for this page even if storage is blocked.
  }
  setGuidance(enabled);
  const popup = byId("context-help");
  helpObserver = new MutationObserver(positionContextHelp);
  for (const trigger of document.querySelectorAll("button[data-help-topic]")) {
    configureHelpTrigger(trigger, trigger.dataset.helpTopic);
  }
  buildRulesHelp();
  byId("show-guidance").addEventListener("change", (event) => {
    setGuidance(event.target.checked);
    try {
      localStorage.setItem(guidancePreference, guidanceEnabled ? "on" : "off");
    } catch {
      // The current preference remains active until the page is left.
    }
  });
  byId("show-rules").addEventListener("click", () => openRules());
  byId("context-help-rules").addEventListener("click", () => {
    if (activeHelp) openRules(activeHelp.topic.id);
  });
  byId("rules").addEventListener("close", () => {
    if (rulesReturnFocus?.isConnected && guidanceEnabled) {
      dismissedHelpTrigger = rulesReturnFocus;
      rulesReturnFocus.focus({ preventScroll: true });
    }
    rulesReturnFocus = null;
  });
  document.addEventListener("pointerover", (event) => {
    if (event.pointerType === "touch") return;
    const trigger = event.target.closest?.("button[data-help-topic]");
    if (!trigger || event.relatedTarget?.closest?.("button[data-help-topic]") === trigger) return;
    hoveredHelpTrigger = trigger;
    openContextHelp(trigger);
  });
  document.addEventListener("pointerout", (event) => {
    const trigger = hoveredHelpTrigger;
    if (!trigger || event.target.closest?.("button[data-help-topic]") !== trigger
      || event.relatedTarget?.closest?.("button[data-help-topic]") === trigger) return;
    hoveredHelpTrigger = null;
    if (dismissedHelpTrigger === trigger && document.activeElement !== trigger) dismissedHelpTrigger = null;
    queueContextHelpClose();
  });
  popup.addEventListener("pointerenter", () => {
    helpPopupHovered = true;
    clearTimeout(helpCloseTimer);
  });
  popup.addEventListener("pointerleave", () => {
    helpPopupHovered = false;
    queueContextHelpClose();
  });
  document.addEventListener("focusin", (event) => {
    openContextHelp(event.target.closest?.("button[data-help-topic]"));
  });
  document.addEventListener("focusout", (event) => {
    if (event.target === dismissedHelpTrigger) dismissedHelpTrigger = null;
    queueContextHelpClose();
  });
  document.addEventListener("click", (event) => {
    const trigger = event.target.closest?.("button[data-help-topic]");
    if (trigger) {
      if (activeHelp?.trigger === trigger && activeHelp.pinned) {
        dismissedHelpTrigger = trigger;
        closeContextHelp();
      } else {
        openContextHelp(trigger, true);
        if (event.detail === 0 && activeHelp?.trigger === trigger) byId("context-help-rules").focus({ preventScroll: true });
      }
    } else if (!popup.contains(event.target)) {
      closeContextHelp();
    }
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || !activeHelp) return;
    event.preventDefault();
    dismissedHelpTrigger = activeHelp.trigger;
    closeContextHelp(popup.contains(document.activeElement));
  });
  window.addEventListener("resize", positionContextHelp);
  document.addEventListener("scroll", positionContextHelp, true);
}

function newDraft() {
  return {
    picks: new Set(), moves: new Map(), moveOrder: [], targets: {},
    rootSource: "", rootMode: "follow", root: 0, save: false, distance: "", openingShift: 0,
    trainingChoice: null, trainingSkill: "", skillDraftChoice: "",
  };
}

function notice(message = "", ok = false) {
  const out = byId("feedback");
  out.textContent = message;
  out.hidden = !message;
  out.classList.toggle("ok", ok);
}

function gameControl(elem, disabled = false) {
  elem.dataset.gameControl = disabled ? "blocked" : "ready";
  elem.disabled = inFlight || disabled;
  return elem;
}

function updateGameControls() {
  for (const control of document.querySelectorAll("[data-game-control]")) {
    control.disabled = inFlight || control.dataset.gameControl === "blocked";
  }
}

function button(label, handler, className, disabled = false, readOnly = false) {
  const elem = make("button", label, className);
  elem.type = "button";
  elem.disabled = disabled;
  elem.addEventListener("click", handler);
  return readOnly ? elem : gameControl(elem, disabled);
}

function selector(options, selected, label, onChange, disabled = false) {
  const elem = make("select");
  elem.setAttribute("aria-label", label);
  for (const option of options) {
    const entry = make("option", option.label);
    entry.value = String(option.value);
    entry.disabled = Boolean(option.disabled);
    elem.append(entry);
  }
  elem.value = String(selected ?? "");
  elem.addEventListener("change", () => onChange(elem.value));
  const hasAlternative = options.some((option) => !option.disabled && String(option.value) !== elem.value);
  return gameControl(elem, disabled || !hasAlternative);
}

function field(label, child) {
  const wrapper = make("label", label);
  wrapper.append(child);
  return wrapper;
}

function setSelectValue(id, value) {
  if (value !== undefined && value !== null && value !== "") byId(id).value = String(value);
}

async function api(payload, signal) {
  const request = payload
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload), signal }
    : { signal };
  const response = await fetch(payload ? "/api/action" : "/api/state", request);
  const result = await response.json();
  if (!response.ok && !result.error) throw new Error("比赛服务暂时没有返回结果。");
  return result;
}

function download(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = make("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function exportOperationLog() {
  if (!state?.recording?.available || downloadingLog) return;
  const control = byId("export-log");
  downloadingLog = true;
  control.disabled = true;
  try {
    const response = await fetch("/api/log");
    if (!response.ok) throw new Error();
    const filename = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/)?.[1];
    download(await response.blob(), filename || state?.recording?.file || "操作日志.jsonl");
    notice("操作日志已导出。", true);
  } catch {
    notice("暂时无法导出操作日志，可以继续比赛。");
  } finally {
    downloadingLog = false;
    control.disabled = !state?.recording?.available;
  }
}

function haltPreview() {
  clearTimeout(previewTimer);
  previewController?.abort();
  previewEpoch += 1;
  previewPlan = null;
}

function adopt(next, reset = false) {
  previewIsCurrent = false;
  const nextKey = [next.phase, next.round, next.current_actor, next.training?.event?.id, next.training?.step, next.skill_draft?.step].join("|");
  if (reset || nextKey !== decisionKey) {
    draft = newDraft();
    preview = null;
  }
  const eligible = next.phase === "plan" ? list(next.covered) : list(next.hand);
  const eligibleIds = new Set(eligible.map(cardUid));
  draft.picks = new Set([...draft.picks].filter((id) => eligibleIds.has(id)));
  decisionKey = nextKey;
  state = next;
  draw();
}

async function dispatch(action, fields = {}) {
  if (inFlight) return;
  inFlight = true;
  previewIsCurrent = false;
  if (byId("commit-plan")) gameControl(byId("commit-plan"), true);
  updateGameControls();
  haltPreview();
  drawPreview();
  notice();
  try {
    const response = await api({ action, ...fields });
    if (!response.error && action === "new_game") byId("show-pile-details").checked = false;
    if (response.state) adopt(response.state, ["new_game", "load", "undo", "director"].includes(action) && !response.error);
    if (response.error) notice(asText(response.error));
    if (!response.error && action === "save" && response.snapshot !== undefined) {
      const blob = new Blob([JSON.stringify(response.snapshot, null, 2)], { type: "application/json" });
      const raceName = state?.meeting?.race_name || defaultMeeting.race_name;
      download(blob, raceName + "-第" + (state?.round || 0) + "轮.json");
      notice("存档已导出。", true);
    }
    if (!response.error && action === "load") notice("已载入存档。", true);
    if (!response.error && action === "new_game") {
      setupVisible = false;
      updateSetup();
    }
  } catch (error) {
    notice("未能完成操作：" + asText(error));
  } finally {
    inFlight = false;
    updateGameControls();
    updateSetupAvailability();
    if (state?.phase === "plan") schedulePreview();
  }
}

function draw() {
  const meeting = { ...defaultMeeting, ...state?.meeting };
  const facts = [meeting.surface + " " + meeting.distance_m + " 米", meeting.direction_label, meeting.season, meeting.weather, meeting.going].filter(Boolean).join(" · ");
  byId("course-name").textContent = meeting.course_name;
  document.title = meeting.course_name + " · " + tableName();
  byId("setup-meeting").textContent = state?.role_trial ? facts : meeting.race_name + " · " + facts;
  byId("meeting-name").textContent = meeting.race_name;
  byId("meeting-details").textContent = " · " + facts;
  const note = byId("meeting-note");
  note.textContent = meeting.track_note || "";
  note.hidden = !note.textContent;
  drawStage();
  updateSetup();
  const active = Boolean(state && !["setup", "skill_draft"].includes(state.phase) && list(state.horses).length);
  byId("race-panel").hidden = !active;
  byId("race-details").hidden = !active;
  gameControl(byId("undo"), !state?.history_available);
  gameControl(byId("export-save"), !state?.can_save);
  for (const control of byId("director-buttons").querySelectorAll("button")) {
    gameControl(control, state?.can_director !== true);
  }
  byId("director-status").textContent = state?.director_unavailable_reason || "";
  byId("export-log").disabled = !state?.recording?.available || downloadingLog;
  if (active) {
    drawRace(meeting);
    drawLog();
  }
  drawPiles();
  drawDecision();
  drawVouchers();
  drawDraftedSkills();
  updateGameControls();
}

function drawStage() {
  const phase = state?.phase;
  byId("phase-steps").replaceChildren(...steps.map(([id, label]) => {
    const elem = make("li", label);
    if (phase === id) elem.setAttribute("aria-current", "step");
    return elem;
  }));
  const label = steps.find(([id]) => id === phase)?.[1];
  const progress = state?.round > 0 && !["setup", "training", "skill_draft"].includes(phase) ? "第 " + state.round + "／18 轮 · " : "";
  byId("phase-heading").textContent = label ? progress + label : "正在读取比赛";
  byId("phase-guide").textContent = guides[phase] || "";
  configureHelpTrigger(byId("phase-hint"), phaseHelpTopics[phase]);
  if (state?.role_trial) {
    const horse = myHorse();
    const variant = trialVariant(state.role_trial.mode);
    const details = byId("trial-current") || make("details");
    details.hidden = !horse;
    if (horse) {
      details.id = "trial-current";
      details.replaceChildren(make("summary", variant.name + " · " + horseName(horse) + "的专属牌"),
        make("p", variant.roles[horse.role]), make("p", variant.description, "muted"));
      byId("phase-guide").after(details);
    }
  }
}

function trialVariant(id) {
  return state.role_trial.variants.find((item) => item.id === id);
}

function repeatTrial() {
  setupVisible = true;
  updateSetup();
  setSelectValue("role-choice", myHorse().role);
  if (state.rivals) setSelectValue("rival-count", state.rivals.count);
  else setSelectValue("npc-count", state.npc_count);
  setSelectValue("seed", state.seed);
  drawRoleDescription();
  updateFieldCount();
  byId("trial-variant").focus();
  notice("已填入本局角色、人数和种子。选好对照规则再开始，赛前选择仍由你决定。", true);
}

function updateTrialSetup() {
  const { mode, variants } = state.role_trial;
  if (!byId("trial-variant")) {
    const row = make("div", undefined, "trial-settings");
    const select = selector(variants.map(({ id, name }) => ({ value: id, label: name })),
      mode, "角色规则", drawRoleDescription);
    select.id = "trial-variant";
    const note = make("p", "", "muted");
    note.id = "trial-description";
    const repeat = button("沿用本局种子", repeatTrial);
    repeat.id = "trial-repeat";
    row.append(field("角色规则", select), note, repeat);
    byId("setup-form").prepend(row);
  }
  if (!setupVisible) setSelectValue("trial-variant", mode);
  byId("trial-repeat").hidden = !myHorse();
}

function setupRivals() {
  if (!byId("rival-count")) {
    for (const id of ["initial-npc-mode", "npc-count", "practice-npc-mode"]) {
      const control = byId(id);
      control.closest("label").hidden = true;
      gameControl(control, true);
    }
    byId("pacer-mode-note").hidden = true;
    byId("setup-form").classList.add("rivals-form");
    const choices = [3, 4, 5].map((value) => ({ value, label: value + " 名（" + (value + 1) + " 人桌）" }));
    const select = selector(choices, state.rivals.count, "策略牌手", updateFieldCount);
    select.id = "rival-count";
    select.setAttribute("aria-describedby", "starting-field-note");
    byId("role-choice").closest("label").after(field("策略牌手", select));
  }
  if (!setupVisible) setSelectValue("rival-count", state.rivals.count);
}

function updateSetup() {
  const panel = byId("setup-panel");
  panel.hidden = state?.phase !== "setup" && !setupVisible;
  const select = byId("role-choice");
  const oldRole = select.value;
  const options = list(state?.roles).map((role) => {
    const option = make("option", role.name + (role.en ? " · " + role.en : ""));
    option.value = role.id;
    return option;
  });
  select.replaceChildren(...options);
  if (options.some((item) => item.value === oldRole)) select.value = oldRole;
  if (state?.role_trial) {
    updateTrialSetup();
    if (!oldRole || (!setupVisible && myHorse())) select.value = myHorse()?.role || "side";
  }
  if (state?.rivals) setupRivals();
  if (state?.npc_mode) setSelectValue("initial-npc-mode", state.npc_mode);
  const count = byId("npc-count");
  count.max = String(state?.max_npc_count ?? 12);
  if (state && !count.dataset.initialized) {
    count.value = String(state.default_npc_count ?? 11);
    count.dataset.initialized = "true";
  }
  updateFieldCount();
  drawRoleDescription();
}

function updateFieldCount() {
  if (state?.rivals) {
    const total = state.rivals.total;
    const requested = Number(byId("rival-count").value);
    const table = (count) => "你 ＋ " + count + " 名策略牌手 ＋ " + (total - count - 1) + " 匹陪跑，共 " + total + " 匹";
    byId("starting-field-note").textContent = table(requested) + "。策略牌手各自用牌，陪跑也参与排名。";
    byId("race-subheading").textContent = tableName() + " · " + table(myHorse() ? state.rivals.count : requested);
    updateSetupAvailability();
    return;
  }
  const count = byId("npc-count");
  const requested = count.valueAsNumber;
  const valid = Number.isInteger(requested) && requested >= 1 && requested <= Number(count.max);
  const hint = "全场超过 12 匹时，后排出闸。";
  byId("starting-field-note").textContent = valid ? "本场共 " + (requested + 1) + " 匹马。" + hint : hint;
  const racing = list(state?.horses);
  const npcCount = racing.length ? racing.filter((horse) => horseId(horse) !== humanId()).length : valid ? requested : state?.default_npc_count ?? 11;
  byId("race-subheading").textContent = tableName() + " · 你指挥 1 匹，电脑指挥 " + npcCount + " 匹";
  updateSetupAvailability();
}

function updateSetupAvailability() {
  if (!inFlight) gameControl(byId("start-race"), !state || !byId("setup-form").checkValidity());
}

function drawRoleDescription() {
  const role = list(state?.roles).find((item) => String(item.id) === byId("role-choice").value);
  const unique = role?.unique && skillInfo(role.unique);
  const variant = state?.role_trial && trialVariant(byId("trial-variant").value);
  if (variant) byId("trial-description").textContent = variant.description;
  const details = [variant ? variant.roles[role.id] : role?.description];
  if (unique) details.push("固有凭证 · " + cardName(unique) + "。兑换后随机洗入抽牌堆。");
  byId("role-description").textContent = details.filter(Boolean).join(" ");
}

function drawCourse(meeting) {
  const out = byId("course");
  const currentRound = number(state.round);
  const roundLabel = currentRound ? "第 " + currentRound + " 轮 · " + (state.track?.segment || "") : "起终线";
  const diagram = svg("svg", {
    viewBox: "0 0 255 109",
    role: "img",
    "aria-label": meeting.race_name + "，" + meeting.direction_label + "赛程。" + roundLabel,
  });
  const radius = 26;
  const centerY = 55;
  const left = 45;
  const right = left + 2 * Math.PI * radius;
  const top = centerY - radius;
  const bottom = centerY + radius;
  const finish = left + (right - left) * 4 / 6;
  const straight = (from, to, y) => (part) => [from + (to - from) * part, y];
  const bend = (centerX, from) => (part) => {
    const angle = from - Math.PI * part;
    return [centerX + radius * Math.cos(angle), centerY + radius * Math.sin(angle)];
  };
  const sections = [
    { count: 2, point: straight(finish, right, bottom) },
    { count: 3, point: bend(right, Math.PI / 2), arc: true },
    { count: 6, point: straight(right, left, top) },
    { count: 3, point: bend(left, -Math.PI / 2), arc: true },
    { count: 4, point: straight(left, finish, bottom) },
  ];
  const svgPoint = (point) => point.map((value) => value.toFixed(2)).join(" ");
  const ticks = [];
  let round = 0;
  let marker = [finish, bottom];
  for (const section of sections) {
    for (let step = 0; step < section.count; step += 1) {
      round += 1;
      const start = section.point(step / section.count);
      const end = section.point((step + 1) / section.count);
      const current = round === currentRound;
      const drawing = section.arc ? "A " + radius + " " + radius + " 0 0 0 " : "L ";
      const segment = svg("path", {
        d: "M " + svgPoint(start) + " " + drawing + svgPoint(end),
        "data-course-round": round,
        fill: "none",
        stroke: current ? "#0b5952" : round < currentRound ? "#86aca0" : "#c4d1cc",
        "stroke-width": current ? 8 : 6,
        "stroke-linecap": "round",
      });
      const trackInfo = list(state.track_all)[round - 1];
      segment.append(svg("title", {}, "第 " + round + " 轮" + (trackInfo?.segment ? " · " + trackInfo.segment : "")));
      diagram.append(segment);
      if (current && state.phase !== "finished") marker = section.point((step + .5) / section.count);
      if (round < 18) ticks.push(svg("circle", { cx: end[0], cy: end[1], r: 1.35, fill: "#fff" }));
    }
  }
  diagram.append(...ticks);
  diagram.append(
    svg("path", {
      d: "M151 42H108 M114 37L107 42L114 47 M108 68H151 M145 63L152 68L145 73",
      fill: "none", stroke: "#416966", "stroke-width": 2.2, "stroke-linecap": "round", "stroke-linejoin": "round",
    }),
    svg("line", { x1: finish, x2: finish, y1: bottom - 8, y2: bottom + 9, stroke: "#182f32", "stroke-width": 1.8 }),
    svg("circle", { "data-course-marker": currentRound, cx: marker[0], cy: marker[1], r: 4.6, fill: "#0b5952", stroke: "#fff", "stroke-width": 2 }),
    svg("text", { x: 128, y: 60, "text-anchor": "middle", "font-size": 15, fill: "#294b49" }, currentRound + " / 18"),
    svg("text", { x: left, y: 105, "font-size": 14, fill: "#294b49" }, "逆时针"),
    svg("text", { x: finish, y: 105, "text-anchor": "middle", "font-size": 14, fill: "#294b49" }, "起终线"),
  );
  out.replaceChildren(diagram);
}

function routePoint(entry) {
  if (Array.isArray(entry) && entry.length === 2) return { x: number(entry[0], NaN), lane: number(entry[1], NaN) };
  const point = entry?.end || entry?.to || entry;
  if (Array.isArray(point)) return routePoint(point);
  return { x: number(point?.x ?? point?.nose, NaN), lane: number(point?.lane, NaN) };
}

function previewPoints(result, person) {
  const endpoint = routePoint(result.end);
  if (!person || !Number.isFinite(endpoint.x) || !Number.isFinite(endpoint.lane)) return [];
  let x = person.x;
  let lane = person.lane;
  const points = [{ x, lane }];
  if (result.retreat) {
    x -= result.retreat;
    points.push({ x, lane });
  }
  for (const action of list(result.route)) {
    if (action.kind === "lane") lane += action.direction * action.steps;
    else if (action.kind === "forward") x += result.predicted_forward ?? action.amount;
    else {
      const point = routePoint(action);
      if (!Number.isFinite(point.x) || !Number.isFinite(point.lane)) continue;
      ({ x, lane } = point);
    }
    points.push({ x, lane });
  }
  points.push(endpoint);
  return points.filter((point, index) => index === 0 || point.x !== points[index - 1].x || point.lane !== points[index - 1].lane);
}

function tacticSymbol(style) {
  if (!Object.hasOwn(tacticShapes, style)) return null;
  const [tag, attributes] = tacticShapes[style];
  return svg(tag, { ...attributes, "data-tactic-shape": style, "aria-hidden": "true" });
}

function tacticIcon(style) {
  const symbol = tacticSymbol(style);
  if (!symbol) return null;
  const icon = svg("svg", { class: "tactic-icon", viewBox: "0 0 12 12", fill: "currentColor", "aria-hidden": "true" });
  icon.append(symbol);
  return icon;
}

function drawTacticLegend() {
  const legend = byId("tactic-legend");
  legend.hidden = !list(state.horses).some(horseTactic);
  if (legend.hidden) return;
  if (state.rivals) legend.firstElementChild.textContent = "彩色为牌手 · 灰色为陪跑";
  const items = [];
  for (const style of Object.keys(tacticShapes)) {
    const tactic = state.pacer_tactics[style];
    if (!tactic?.label) continue;
    const item = make("li");
    item.append(tacticIcon(style), make("span", tactic.label));
    if (tactic.description) item.title = tactic.description;
    items.push(item);
  }
  byId("tactic-legend-list").replaceChildren(...items);
}

function horseOutline(nose, lane, stride, halfHeight) {
  const start = nose - stride * 1.43;
  const right = nose + stride * .44;
  const bodyEnd = right - Math.min(9, stride * .58);
  const points = [
    [start, lane - halfHeight], [bodyEnd, lane - halfHeight], [right, lane],
    [bodyEnd, lane + halfHeight], [start, lane + halfHeight],
  ].map((pair) => pair.join(",")).join(" ");
  return { start, bodyEnd, points };
}

function drawBoard() {
  const horses = list(state?.horses).filter((horse) => Number.isFinite(number(horse.x, NaN)));
  const snapshot = state?.round > 0 ? state.round_snapshot : null;
  const ghosts = horses.flatMap((horse, index) => {
    if (horseId(horse) === humanId()) return [];
    const start = snapshot?.[horseId(horse)];
    if (!Number.isFinite(start?.x) || !Number.isFinite(start.lane)) return [];
    if (start.x === horse.x && start.lane === horse.lane) return [];
    const overlapsCurrent = horses.some((current) => current.lane === start.lane && Math.abs(current.x - start.x) <= 1);
    return [{ horse, index, start, overlapsCurrent }];
  });
  byId("board-position-legend").hidden = !ghosts.length;
  if (!horses.length) {
    byId("board").replaceChildren();
    return;
  }
  const predicted = state.phase === "plan" && previewIsCurrent && preview?.valid;
  const route = predicted ? previewPoints(preview, myHorse()) : [];
  const xs = horses.map((horse) => number(horse.x)).concat(route.map((point) => point.x), ghosts.map(({ start }) => start.x));
  let from = Math.floor(Math.min(...xs)) - 4;
  let to = Math.ceil(Math.max(...xs)) + 5;
  const missing = Math.max(0, 28 - (to - from + 1));
  from -= Math.floor(missing / 2);
  to += Math.ceil(missing / 2);
  const cols = to - from + 1;
  const width = 1040;
  const left = 35;
  const yStart = 35;
  const laneHeight = 27;
  const stride = (width - left - 12) / cols;
  const xAt = (value) => left + (value - from + .5) * stride;
  const yAt = (value) => yStart + (value - .5) * laneHeight;
  const board = svg("svg", { viewBox: "0 0 " + width + " 369", role: "img", "aria-label": "十二道跟拍棋盘，往右前进" });
  const mud = new Set(list(state.track?.mud).map(Number));
  const curve = number(state.track?.curve);
  const bandByLane = new Map(list(state.curve_bands).flatMap((band) => list(band.lanes).map((lane) => [lane, band.band])));
  for (let lane = 1; lane <= 12; lane += 1) {
    const bandShade = curve ? curveBandShades[bandByLane.get(lane) - 1] : undefined;
    const fill = mud.has(lane) ? "#e6dbc8" : bandShade || (lane % 2 ? "#e8f2ed" : "#f4f8f5");
    board.append(svg("rect", { x: left, y: yStart + (lane - 1) * laneHeight, width: width - left - 12, height: laneHeight, fill, stroke: "#aabdb3", "stroke-width": .7 }));
    board.append(svg("text", { x: 27, y: yAt(lane) + 4, "text-anchor": "end", "font-size": 12, fill: "#355450" }, lane));
  }
  if (curve && bandByLane.size) {
    for (let lane = 2; lane < 12; lane += 2) {
      const y = yStart + lane * laneHeight;
      board.append(svg("line", { x1: left, x2: width - 12, y1: y, y2: y, stroke: "#83968c", "stroke-width": 1.5 }));
    }
  }
  const interval = cols > 60 ? 5 : cols > 38 ? 2 : 1;
  const firstTick = Math.ceil(from / interval) * interval;
  for (let position = firstTick; position <= to; position += interval) {
    const x = left + (position - from) * stride;
    const marked = interval === 5 || position % 4 === 0;
    board.append(svg("line", { x1: x, x2: x, y1: yStart, y2: yStart + 12 * laneHeight, stroke: marked ? "#9fb2aa" : "#cbd7cf", "stroke-width": marked ? 1 : .6 }));
    if (marked) board.append(svg("text", { x: xAt(position), y: 29, "text-anchor": "middle", "font-size": 11, fill: "#4b625c" }, position));
  }
  board.append(svg("text", { x: width - 14, y: 13, "text-anchor": "end", "font-size": 13, fill: "#254941" }, "前进方向 →"));
  const ghostBadges = [];
  for (const { horse, index, start, overlapsCurrent } of ghosts) {
    const nose = xAt(start.x);
    const lane = yAt(start.lane);
    const outline = horseOutline(nose, lane + 3, stride, 7.5);
    const badge = horseBadge(horse, index);
    const colour = colourFor(horse, index);
    const id = horseId(horse);
    const title = badge + "号 · " + horseName(horse) + " · 轮初 · 第 " + start.lane + " 道，马鼻第 " + start.x + " 格";
    const token = svg("g", { class: "board-horse-ghost", "data-ghost-horse-id": id });
    token.append(svg("title", {}, title));
    token.append(svg("polygon", { points: outline.points, stroke: colour }));
    if (overlapsCurrent) {
      const tagWidth = badge.length > 1 ? 15 : 10;
      const tagX = nose + 3;
      const tagTop = lane + 10.7;
      const tag = svg("g", { class: "board-ghost-badge", "data-ghost-badge-id": id });
      tag.append(svg("title", {}, title));
      tag.append(svg("line", { x1: nose, y1: lane + 8.9, x2: tagX, y2: tagTop, stroke: colour }));
      tag.append(svg("rect", { x: tagX - tagWidth / 2, y: tagTop, width: tagWidth, height: 8.2, rx: 2, stroke: colour }));
      tag.append(svg("text", { x: tagX, y: tagTop + 6.8, "text-anchor": "middle", fill: colour }, badge));
      ghostBadges.push(tag);
    } else {
      token.append(svg("text", {
        x: (outline.start + outline.bodyEnd) / 2, y: lane + 7,
        "font-size": 12, "font-weight": 700, "text-anchor": "middle", fill: colour,
      }, badge));
    }
    board.append(token);
  }
  if (route.length > 1) {
    board.append(svg("polyline", {
      points: route.map((step) => xAt(step.x) + "," + yAt(step.lane)).join(" "),
      fill: "none", stroke: colours[0], "stroke-width": 2.5, "stroke-dasharray": "6 4",
    }));
    const end = route.at(-1);
    board.append(svg("circle", { cx: xAt(end.x), cy: yAt(end.lane), r: 6, fill: "#fff", stroke: colours[0], "stroke-width": 2 }));
  }
  for (const [index, horse] of horses.entries()) {
    const nose = xAt(horse.x);
    const lane = yAt(horse.lane);
    const { start, bodyEnd, points } = horseOutline(nose, lane, stride, 9);
    const colour = colourFor(horse, index);
    const badge = horseBadge(horse, index);
    const token = svg("g", { "data-horse-id": horseId(horse) });
    const tactic = horseTactic(horse);
    const style = isRival(horse) ? "策略牌手 · " + rivalStyle(horse) : tactic?.label ? "战术 " + tactic.label : horse.pacer ? "通用陪跑" : "";
    const location = "第 " + horse.lane + " 道，马鼻第 " + horse.x + " 格";
    token.append(svg("title", {}, [runnerLabel(horse), style, location, tactic?.description].filter(Boolean).join(" · ")));
    token.append(svg("polygon", {
      points,
      fill: colour,
      stroke: horseId(horse) === activeHorseId() ? "#182528" : "#fff",
      "stroke-width": horseId(horse) === activeHorseId() ? 2 : 1,
    }));
    const glyph = tactic ? tacticSymbol(horse.style) : null;
    const bodyCenter = (start + bodyEnd) / 2;
    const bodyWidth = bodyEnd - start;
    const labelWidth = badge.length > 1 ? 16 : 12;
    const sideBySide = glyph && bodyWidth >= labelWidth + 22;
    if (glyph) {
      const iconX = sideBySide ? start + 9 : bodyCenter;
      const iconY = sideBySide ? lane : lane - 11;
      glyph.setAttribute("transform", "translate(" + (iconX - 6) + " " + (iconY - 6) + ")");
      glyph.setAttribute("class", "board-tactic-symbol");
      token.append(glyph);
    }
    token.append(svg("text", {
      x: bodyCenter + (sideBySide ? 8 : 0), y: lane + (glyph && !sideBySide ? 8 : 4),
      class: "board-horse-number", "font-size": 12, "font-weight": 700, "text-anchor": "middle",
      fill: "#fff", stroke: bodyWidth >= labelWidth + 4 ? "none" : colour,
      "stroke-width": 2.4, "stroke-linejoin": "round", "paint-order": "stroke",
    }, badge));
    board.append(token);
  }
  board.append(...ghostBadges);
  byId("board").replaceChildren(board);
}

function horseNumber(horse, fallback) {
  const suffix = /^p(\d+)$/.exec(String(horseId(horse)));
  return suffix ? Number(suffix[1]) : fallback;
}

function horseBadge(horse, index) {
  return horseId(horse) === humanId() ? "你" : String(horseNumber(horse, index));
}

function colourFor(horse, index) {
  if (state?.rivals && horse.pacer) return "#637482";
  return colours[horseNumber(horse, index) % colours.length];
}

function curveName(track) {
  const direction = track.direction === "right" ? "右" : "左";
  return ["直道", direction + "缓弯", direction + "急弯"][number(track.curve)] || "弯道";
}

function drawTrackTable() {
  const table = make("table", undefined, "track-table");
  const header = make("thead");
  const labels = make("tr");
  for (const label of ["轮次", "赛段", "弯道", "烂地马道"]) {
    const th = make("th", label);
    th.scope = "col";
    labels.append(th);
  }
  header.append(labels);
  const body = make("tbody");
  for (const [index, entry] of list(state.track_all).entries()) {
    const round = entry.round ?? index + 1;
    const row = make("tr");
    if (round === state.round) row.setAttribute("aria-current", "step");
    row.append(make("td", round), make("td", entry.segment || "—"), make("td", curveName(entry)), make("td", list(entry.mud).join("、") || "—"));
    body.append(row);
  }
  table.append(header, body);
  byId("track-table").replaceChildren(table);
}

function drawRace(meeting) {
  const track = state.track || {};
  const rounds = list(state.track_all).length || 18;
  const distance = meeting.distance_m;
  const to = Math.round(state.round * distance / rounds);
  const from = Math.max(0, Math.round((state.round - 1) * distance / rounds));
  let raceDistance = "全程 " + distance + " 米 · 待出闸";
  if (state.phase === "finished") raceDistance = "已完成 " + distance + " 米全程";
  else if (state.round > 0) raceDistance = "本轮赛程 " + from + "–" + to + " / " + distance + " 米";
  byId("race-distance").textContent = raceDistance;
  const curve = curveName(track);
  const mud = list(track.mud);
  const curveLoss = track.curve && state.curve_hit_loss
    ? "弯道骰每次命中退 " + state.curve_hit_loss + " 格，外侧各区沿用内侧骰再加掷"
    : "";
  const mudNote = mud.length ? "烂地在第 " + mud.join("、") + " 道" : "暂无烂地";
  byId("race-caption").textContent = [track.segment, curve, curveLoss, mudNote].filter(Boolean).join(" · ");
  const bands = byId("curve-bands");
  const curveBands = track.curve ? list(state.curve_bands) : [];
  bands.hidden = !curveBands.length;
  bands.replaceChildren(...curveBands.map((band) => {
    const lanes = [...band.lanes].sort((a, b) => a - b).join("–");
    const item = make("li", lanes + " 道 · " + band.dice + " 骰");
    item.style.backgroundColor = curveBandShades[band.band - 1];
    return item;
  }));
  drawCourse(meeting);
  drawBoard();
  drawTacticLegend();
  drawTrackTable();
  drawHorseRoster();
}

function remainingResources(horse) {
  const staminaMax = number(horse.stamina_max, 20);
  const gutsMax = number(horse.guts_max, 8);
  return {
    staminaMax, gutsMax,
    stamina: Math.max(0, staminaMax - number(horse.stamina)),
    guts: Math.max(0, gutsMax - number(horse.guts)),
  };
}

function horseDetail(horse, index) {
  const tile = make("article", undefined, "horse-detail");
  tile.style.setProperty("--horse-color", colourFor(horse, index));
  const id = horseId(horse);
  const label = id === humanId() ? "本人" : state.rivals
    ? horseNumber(horse, index) + " 号 · " + (horse.pacer ? "陪跑" : rivalStyle(horse))
    : "电脑 " + horseNumber(horse, index);
  const active = id === activeHorseId() ? (state.phase === "cleanup" ? " · 正在整理" : " · 正在行动") : "";
  const tolerance = list(horse.tolerance).map((entry) => {
    const capacity = entry.capacity ?? entry.cap ?? entry.slots;
    return capacity === undefined ? asText(entry) : "耐受剩 " + Math.max(0, number(capacity) - number(entry.used ?? entry.hits ?? entry.filled)) + " 空位";
  });
  const statusList = Array.isArray(horse.statuses)
    ? horse.statuses.map((entry) => entry.label || entry.name || (entry.kind ? skillLabel(entry.kind) : asText(entry)))
    : Object.entries(horse.statuses || {}).filter(([, value]) => value).map(([name, value]) => asText(value) === "true" ? name : asText(value?.label || name));
  tile.append(
    make("h3", horseName(horse)),
    make("p", label + active, active ? "active-label" : "muted"),
    make("p", horse.lane + " 道 · 马鼻 " + horse.x + " 格"),
  );
  if (horse.pacer) {
    const tactic = horseTactic(horse);
    tile.append(make("p", tactic?.label ? "陪跑战术 · " + tactic.label : "通用陪跑"));
    if (tactic?.description) tile.append(make("p", tactic.description, "muted"));
    tile.append(make("p", "借势参照 " + number(horse.q) + " 格"));
  } else {
    const resources = remainingResources(horse);
    const resourceLabel = make("p", "剩余耐力 " + resources.stamina + "／" + resources.staminaMax + " · 剩余根性 " + resources.guts + "／" + resources.gutsMax);
    tile.append(id === humanId() ? withHelp(resourceLabel, "endurance") : resourceLabel);
  }
  const details = [
    isRival(horse) ? rivalCover(horse) : !horse.pacer && horse.covered_count !== undefined ? "已盖 " + horse.covered_count + " 张" : "",
    state.round >= 1 && state.round <= 3 && number(horse.opening_shift_remaining) > 0
      ? "起跑并道余 " + horse.opening_shift_remaining + " 道" : "",
    ...(!horse.pacer ? tolerance : []),
    horse.mud ? (horse.pacer ? "带有烂地影响" : "下次高速受烂地影响") : "", ...statusList,
  ].filter(Boolean);
  if (details.length) tile.append(make("p", details.join(" · "), "muted"));
  return tile;
}

function rivalStyle(horse) {
  return [horse.style, horse.brain].filter(Boolean).join(" · ");
}

function rivalCover(horse) {
  if (!state.round) return "";
  const order = list(state.order);
  if (state.phase === "cover" && order.indexOf(horseId(horse)) > order.indexOf(humanId())) return "待盖牌";
  if (horse.last_play?.round === state.round) {
    return Number.isInteger(horse.last_play.covered) ? "盖 " + horse.last_play.covered + " 张" : "";
  }
  return "已盖 " + number(horse.covered_count) + " 张 · 待结算";
}

function rivalRoster() {
  const group = make("section");
  group.id = "rival-roster";
  group.append(make("h3", "策略牌手"));
  const grid = make("div", undefined, "rival-grid");
  for (const horse of state.horses.filter(isRival)) {
    const tile = make("article", undefined, "rival-seat");
    tile.dataset.rivalId = horseId(horse);
    tile.style.setProperty("--horse-color", colourFor(horse));
    const heading = make("div", undefined, "rival-identity");
    heading.append(make("span", horseBadge(horse), "horse-badge"), make("strong", horseName(horse)),
      make("span", rivalStyle(horse), "horse-compact-tactic"));
    const { stamina, guts } = remainingResources(horse);
    const reserve = list(horse.tolerance).reduce((sum, item) => sum + Math.max(0, number(item.capacity) - number(item.used)), 0);
    tile.append(heading, make("p", horse.lane + " 道 · " + horse.x + " 格 · 耐 " + stamina +
      (reserve ? " ＋临耐 " + reserve : "") + " · 根 " + guts, "muted"));
    const play = horse.last_play;
    const cover = rivalCover(horse);
    if (play && play.round === state.round) {
      const cards = list(play.cards);
      tile.append(make("p", (cover ? cover + " · " : "") + (cards.length ? "已出 " + cards.join("、") : "本轮未执行卡牌")));
      const log = make("details");
      const summary = ["行动骰 " + play.dice, play.root ? "用根 " + play.root : "", play.save ? "省耐" : "", "净进 " + play.net + " 格"];
      log.append(make("summary", summary.filter(Boolean).join(" · ")), make("p", play.note, "muted"));
      tile.append(log);
    } else if (cover) tile.append(make("p", cover));
    grid.append(tile);
  }
  group.append(grid, make("h3", "陪跑马"));
  return group;
}

function drawHorseRoster() {
  const out = byId("horse-summary");
  const expanded = out.querySelector(".npc-details")?.open;
  const featured = make("div", undefined, "featured-horses");
  const roster = make("div", undefined, "npc-roster");
  const grid = make("div", undefined, "npc-grid");
  const details = make("details", undefined, "npc-details");
  const detailsGrid = make("div", undefined, "npc-details-grid");
  details.open = Boolean(expanded);
  details.append(make("summary", "展开电脑马匹详情"), detailsGrid);
  grid.setAttribute("role", "list");
  grid.setAttribute("aria-label", "电脑马匹");
  for (const [index, horse] of list(state.horses).entries()) {
    const id = horseId(horse);
    if (id === humanId() || id === activeHorseId()) featured.append(horseDetail(horse, index));
    if (id === humanId()) continue;
    detailsGrid.append(horseDetail(horse, index));
    if (isRival(horse)) continue;
    const active = id === activeHorseId();
    const item = make("div", undefined, active ? "horse-compact is-active" : "horse-compact");
    item.setAttribute("role", "listitem");
    item.style.setProperty("--horse-color", colourFor(horse, index));
    if (active) item.setAttribute("aria-current", "true");
    const name = horseName(horse);
    const tactic = horseTactic(horse);
    const resources = remainingResources(horse);
    const stat = horse.pacer ? horse.lane + " 道 · " + horse.x + " 格" : "耐 " + resources.stamina + " · 根 " + resources.guts;
    const detail = horse.pacer
      ? (tactic?.label ? "战术 " + tactic.label : "通用陪跑") + "，第 " + horse.lane + " 道，马鼻第 " + horse.x + " 格"
      : "剩余耐力 " + resources.stamina + "，剩余根性 " + resources.guts;
    const fullText = name + "，" + detail;
    item.title = fullText;
    item.setAttribute("aria-label", "电脑 " + horseNumber(horse, index) + "，" + fullText);
    item.append(
      make("span", horseBadge(horse, index), "horse-badge"),
      make("span", name, "horse-compact-name"),
    );
    if (horse.pacer) {
      const style = make("span", tactic?.label || "通用", "horse-compact-tactic");
      const icon = tactic ? tacticIcon(horse.style) : null;
      if (icon) style.prepend(icon);
      if (tactic?.description) style.title = tactic.description;
      item.append(style);
    }
    item.append(make("span", stat, "horse-compact-stat"));
    grid.append(item);
  }
  if (state.rivals) roster.append(rivalRoster());
  roster.append(grid, details);
  out.replaceChildren(featured, roster);
}

function drawLog() {
  const elem = byId("race-log");
  const messages = list(state.log).slice(-50).reverse();
  elem.replaceChildren(...messages.map((entry) => {
    const round = entry.round > 0 ? "第 " + entry.round + " 轮 · " : "";
    return make("p", round + asText(entry));
  }));
  if (!messages.length) elem.append(make("p", "比赛开始后，这里会记录结算和摆过的练习局面。", "muted"));
  setSelectValue("practice-npc-mode", state.npc_mode);
  const sessionInfo = [];
  if (state.seed !== undefined) sessionInfo.push("当前种子 " + state.seed);
  if (state.balance_version) sessionInfo.push("版本 " + state.balance_version);
  byId("session-seed").textContent = sessionInfo.join(" · ");
  const recording = state.recording;
  const recordingStatus = byId("recording-status");
  recordingStatus.hidden = !recording;
  recordingStatus.textContent = recording?.error
    ? "暂时无法写入操作日志，可以继续比赛。"
    : recording?.available
      ? "操作日志自动保存（" + number(recording.events) + " 条）"
      : "当前没有可导出的操作日志。";
}

function drawDecision() {
  const parent = byId("decision-panel");
  const out = byId("decisions");
  const count = byId("decision-count");
  parent.hidden = !state || state.phase === "setup";
  count.textContent = "";
  if (parent.hidden) return;
  byId("decision-heading").textContent = steps.find(([phase]) => phase === state.phase)?.[1] || "当前操作";
  out.replaceChildren();
  if (state.phase === "training") {
    drawTraining(out);
  } else if (state.phase === "skill_draft") {
    drawSkillDraft(out);
  } else if (["cover", "plan", "discard"].includes(state.phase)) {
    drawCardPhase(out);
  } else if (state.phase === "cleanup") {
    drawCleanup(out);
  } else if (state.phase === "round_end") {
    const result = typeof state.last_result === "string" ? state.last_result : state.last_result?.message;
    if (result) out.append(make("p", result));
    out.append(make("p", "电脑动作和场地记录都可在下方查看。", "muted"));
    const actions = make("div", undefined, "form-actions");
    actions.append(button("进入下一轮", () => dispatch("next"), "primary"));
    out.append(actions);
  } else if (state.phase === "finished") {
    drawFinish(out);
  }
}

function drawTraining(out) {
  const training = state.training || {};
  const event = training.event;
  if (!event) {
    out.append(make("p", "暂无待选事件。"));
    return;
  }
  out.append(make("h3", event.name || event.id));
  byId("decision-count").textContent = "养成 " + (training.step ?? 1) + "／" + (training.total ?? 4);
  const choices = make("div", undefined, "choice-list");
  for (const [index, option] of list(event.options).entries()) {
    if (!option) continue;
    const row = make("div", undefined, "training-choice-row");
    const item = button(asText(option.label || option.name || option), () => {
      draft.trainingChoice = index;
      draft.trainingSkill = "";
      drawDecision();
    }, "choice-button");
    item.setAttribute("aria-pressed", String(draft.trainingChoice === index));
    const detail = option.description || option.text;
    if (detail && asText(detail) !== item.textContent) item.append(make("span", asText(detail), "choice-details"));
    row.append(item);
    const skills = list(option.skills);
    if (skills.length) {
      const help = button("技能效果", () => showTrainingSkills(skills, index), "skill-help", false, true);
      help.setAttribute("aria-haspopup", "dialog");
      help.setAttribute("aria-controls", "training-skill-preview");
      help.setAttribute("aria-label", "查看选项 " + (index + 1) + " 的技能效果");
      row.append(help);
    }
    choices.append(row);
  }
  out.append(choices);
  const selected = list(event.options)[draft.trainingChoice];
  const skills = list(selected?.skills);
  const actions = make("div", undefined, "form-actions");
  const confirm = button("锁定这一项", () => {
    const fields = { choice: draft.trainingChoice };
    if (skills.length) fields.skill_id = draft.trainingSkill || (skills.length === 1 ? cardId(skills[0]) || skills[0] : "");
    dispatch("train", fields);
  }, "primary", !selected || (skills.length > 1 && !draft.trainingSkill));
  if (skills.length) {
    const presets = [{ value: "", label: "选择具体技能" }];
    presets.push(...skills.map((skill) => {
      const id = typeof skill === "string" ? skill : cardId(skill);
      return { value: id, label: typeof skill === "string" ? skillLabel(id) + " · " + id : cardName(skill) };
    }));
    const choice = draft.trainingSkill || (skills.length === 1 ? presets[1].value : "");
    const description = make("p", "", "choice-details");
    description.setAttribute("aria-live", "polite");
    const updateDescription = (value) => {
      const skill = skillInfo(value);
      description.textContent = skill ? describeCard(skill) : "";
    };
    actions.append(field("要学习的技能", selector(presets, choice, "要学习的技能", (value) => {
      draft.trainingSkill = value;
      gameControl(confirm, !value);
      updateDescription(value);
    })));
    updateDescription(choice);
    out.append(description);
  }
  actions.append(confirm);
  out.append(actions);
}

function draftedSkillList(cards) {
  const ordered = make("ol", undefined, "drafted-skill-list");
  for (const card of cards) {
    const item = make("li");
    item.append(make("strong", cardName(card)), make("p", describeCard(card), "choice-details"));
    ordered.append(item);
  }
  return ordered;
}

function updateSkillDraftControls() {
  if (state?.phase !== "skill_draft") return;
  const confirm = byId("draft-skill-confirm");
  if (confirm) gameControl(confirm, !draft.skillDraftChoice);
}

function drawSkillDraft(out) {
  const skillDraft = state.skill_draft || {};
  const choices = list(skillDraft.choices);
  const selected = list(skillDraft.selected);
  const step = skillDraft.step;
  if (!choices.some((card) => cardId(card) === draft.skillDraftChoice)) draft.skillDraftChoice = "";
  byId("decision-count").textContent = "第 " + (step ?? 1) + "／" + (skillDraft.total ?? 3) + " 轮 · 二选一";
  const pool = skillDraft.pool_label || "黄技与蓝技";
  const size = skillDraft.pool_size ? "，共 " + skillDraft.pool_size + " 种" : "";
  out.append(make("p", "技能池为" + pool + size + "。", "muted"));

  const cards = make("div", undefined, "card-list skill-draft-choices");
  cards.id = "skill-draft-choices";
  cards.setAttribute("role", "group");
  cards.setAttribute("aria-label", "本轮候选技能");
  const updatePressed = () => {
    for (const choice of cards.children) {
      choice.setAttribute("aria-pressed", String(choice.dataset.skillId === draft.skillDraftChoice));
    }
    updateSkillDraftControls();
  };
  for (const card of choices) {
    const id = cardId(card);
    const option = button(undefined, () => {
      if (inFlight) return;
      draft.skillDraftChoice = id;
      updatePressed();
    }, "card");
    option.dataset.skillId = id;
    appendCardFace(option, card);
    cards.append(option);
  }
  out.append(cards);

  const actions = make("div", undefined, "form-actions");
  const confirm = button("确认选择", () => {
    if (inFlight || state.phase !== "skill_draft" || state.skill_draft?.step !== step) return;
    if (choices.some((card) => cardId(card) === draft.skillDraftChoice)) {
      dispatch("draft_skill", { skill_id: draft.skillDraftChoice, step });
    }
  }, "primary");
  confirm.id = "draft-skill-confirm";
  actions.append(confirm);
  out.append(actions, make("h3", "已选技能（" + selected.length + " 张）", "drafted-skill-heading"));
  if (selected.length) out.append(draftedSkillList(selected));
  updatePressed();
}

function drawDraftedSkills() {
  const panel = byId("drafted-skills-panel");
  const cards = list(state?.skill_draft?.selected);
  const show = cards.length > 0 && !["setup", "training", "skill_draft"].includes(state?.phase);
  panel.hidden = !show;
  const out = byId("drafted-skills");
  out.replaceChildren();
  if (show) out.append(draftedSkillList(cards));
}

function skillInfo(id) {
  const catalog = state.skill_catalog || state.training?.skill_catalog || state.cards || {};
  return Array.isArray(catalog) ? catalog.find((card) => cardId(card) === id) : catalog[id];
}

function showTrainingSkills(skills, index) {
  byId("training-skill-heading").textContent = "选项 " + (index + 1) + " 的技能效果";
  byId("training-skill-list").replaceChildren(...skills.map((skill) => {
    const id = typeof skill === "string" ? skill : cardId(skill);
    const data = skillInfo(id) || (typeof skill === "object" ? skill : null);
    const item = make("li");
    const heading = make("h3", data ? cardName(data) : skillLabel(id));
    heading.append(make("span", id, "training-skill-id"));
    item.append(heading, make("p", data ? describeCard(data) : "暂未提供技能说明。"));
    return item;
  }));
  byId("training-skill-preview").showModal();
}

const skillNames = {
  Y01: "合拍加速", Y02: "集中强化", Y03: "自由步幅", Y04: "横向伸展", Y05: "动作连携",
  Y06: "借势加力", Y07: "再见一步", Y08: "头部争先", Y09: "并肩较量", Y10: "外区发力",
  B01: "化险为夷", B02: "摆脱烂地", B03: "忙中有序", B04: "整理下轮",
  R01: "近线施压", R02: "扰乱节奏", R03: "切断借势",
};

function skillLabel(id) {
  return state?.cards?.[id]?.name || skillNames[id] || id;
}

function describeCard(card) {
  if (card?.description) return asText(card.description);
  const dice = " · " + number(card?.dice) + " 额外骰";
  if (card?.speed) return "前进 " + card.speed + " 格" + dice;
  if (card?.lane) return "至多换 " + card.lane + " 道" + dice;
  if (cardKind(card) === "recover") return "原地回复 " + number(card.heal) + " 点" + dice;
  if (card?.capacity) return "备用容量 " + card.capacity;
  return cardKind(card) === "skill" ? skillLabel(cardId(card)) : "";
}

const pileCodes = {
  speed: { prefix: "速", value: "speed", publicId: /^S\d+$/ },
  lane: { prefix: "换", value: "lane", publicId: /^L\d+$/ },
  recover: { prefix: "存耐", value: "heal", publicId: /^R\d+$/ },
  tolerance: { prefix: "耐受", value: "capacity", publicId: /^T\d+$/ },
};

function pileCardLabel(card) {
  const code = pileCodes[cardKind(card)];
  if (!code) return card.name || "卡牌";
  const shortCode = code.prefix + String(card[code.value]).padStart(2, "0");
  return code.publicId.test(cardId(card)) ? shortCode : shortCode + " · " + card.name;
}

function drawPileCards(out, pile) {
  const entries = list(pile.cards).map((card) => {
    const item = make("li", pileCardLabel(card) + "×" + card.count);
    item.title = describeCard(card);
    return item;
  });
  out.replaceChildren(...(entries.length ? entries : [make("li", "空", "muted")]));
}

function drawPiles() {
  const piles = state?.player?.piles;
  const panel = byId("pile-panel");
  panel.hidden = state?.phase === "setup" || !piles;
  if (panel.hidden) return;

  byId("pile-counts").textContent = "抽牌堆 " + piles.draw.count + " 张 · 弃牌堆 " + piles.discard.count + " 张";
  const details = byId("pile-details");
  details.hidden = !byId("show-pile-details").checked;
  if (details.hidden) return;
  drawPileCards(byId("draw-pile-cards"), piles.draw);
  drawPileCards(byId("discard-pile-cards"), piles.discard);
}

function appendCardFace(elem, card) {
  const colourLabel = { yellow: "黄技", blue: "蓝技", red: "红技" }[card.color];
  const kindLabel = colourLabel || kindNames[cardKind(card)] || cardKind(card) || "卡牌";
  elem.append(
    make("span", cardId(card) + " · " + kindLabel, "card-kind"),
    make("strong", cardName(card)),
    make("span", describeCard(card), "card-effect"),
  );
}

function cardPicker(card, onToggle) {
  const elem = button(undefined, () => {
    onToggle(cardUid(card));
    elem.setAttribute("aria-pressed", String(draft.picks.has(cardUid(card))));
  }, "card");
  elem.setAttribute("aria-pressed", String(draft.picks.has(cardUid(card))));
  appendCardFace(elem, card);
  if (state.phase === "plan" && cardKind(card) === "recover" && number(card.heal_other_card_decay) > 0) {
    const recovery = make("span", "", "card-recovery");
    recovery.dataset.recoverUid = cardUid(card);
    elem.append(recovery);
  }
  if (state.role_trial && state.phase === "plan" && ["CC", "DC", "EC"].includes(cardId(card))) {
    const note = make("span", "", "card-recovery");
    note.dataset.trialUid = cardUid(card);
    elem.append(note);
  }
  return elem;
}

function trialCardValue(card, selected) {
  if (cardId(card) === "EC") return draft.root > 0 ? 2 : 0;
  if (cardId(card) === "CC") return 2;
  const otherSpeeds = selected.filter((c) => cardKind(c) === "speed" && cardUid(c) !== cardUid(card));
  return Math.max(0, 2 - otherSpeeds.length);
}

function trialBonuses() {
  const selected = selectedCards();
  const bonuses = [];
  for (const [ids, label] of [[["CC", "DC"], "调息步提供回复"], [["EC"], "后劲步追加前进"]]) {
    const matching = selected.filter((card) => ids.includes(cardId(card)));
    if (matching.length) bonuses.push([label, matching.reduce((n, card) => n + trialCardValue(card, selected), 0)]);
  }
  return bonuses;
}

function drawRecoveryValues() {
  const selected = new Set(selectedCards().map(cardUid));
  const cards = new Map(list(state?.covered).map((card) => [cardUid(card), card]));
  for (const line of document.querySelectorAll("[data-recover-uid]")) {
    const card = cards.get(line.dataset.recoverUid);
    if (!card) continue;
    const uid = cardUid(card);
    const isSelected = selected.has(uid);
    const otherCards = selected.size - Number(isSelected);
    const resolved = previewIsCurrent && isSelected ? preview?.recover_heals?.[uid] : undefined;
    const recovery = resolved ?? Math.max(0, number(card.heal) - otherCards * number(card.heal_other_card_decay));
    const label = isSelected ? "本轮可回 " : "若选此牌可回 ";
    line.textContent = label + recovery + " 点";
  }
  if (state?.role_trial) {
    for (const line of document.querySelectorAll("[data-trial-uid]")) {
      const card = cards.get(line.dataset.trialUid);
      const bonus = trialCardValue(card, selectedCards());
      const label = selected.has(cardUid(card)) ? "本轮" : "若选此牌";
      line.textContent = label + (cardId(card) === "EC" ? "额外加速 " + bonus + " 格" : "提供回复 " + bonus + " 点");
    }
  }
}

function drawCardPhase(out) {
  const phase = state.phase;
  const isPlan = phase === "plan";
  const cards = isPlan ? list(state.covered) : list(state.hand);
  const cardList = make("div", undefined, "card-list");
  const updateCount = () => {
    byId("decision-count").textContent = "已选 " + draft.picks.size + "／" + cards.length + " 张";
  };
  for (const card of cards) {
    cardList.append(cardPicker(card, (id) => {
      if (draft.picks.has(id)) draft.picks.delete(id);
      else draft.picks.add(id);
      updateCount();
      if (isPlan) {
        drawPlanFields();
        schedulePreview();
      }
    }));
  }
  if (!cards.length) cardList.append(make("p", isPlan ? "这轮没有盖牌。仍可查看凭证，并确认零张牌的计划。" : "当前手中没有牌。", "muted"));
  out.append(cardList);
  updateCount();
  const actions = make("div", undefined, "form-actions");
  if (isPlan) {
    const panels = make("div", undefined, "plan-grid");
    const planFields = make("div", undefined, "plan-fields");
    planFields.id = "plan-fields";
    const previewBox = make("div", undefined, "preview");
    previewBox.id = "plan-preview";
    previewBox.setAttribute("aria-live", "polite");
    panels.append(planFields, previewBox);
    out.append(panels);
    const commit = button("承诺并结算", () => {
      if (previewIsCurrent && preview?.valid && previewPlan) dispatch("commit", { plan: previewPlan });
    }, "primary", !(previewIsCurrent && preview?.valid));
    commit.id = "commit-plan";
    actions.append(commit);
  } else if (phase === "cover") {
    actions.append(button("盖好这些牌", () => dispatch("cover", { cards: [...draft.picks] }), "primary"));
  } else {
    actions.append(button("弃掉选中牌并补牌", () => dispatch("discard", { cards: [...draft.picks] }), "primary"));
  }
  out.append(actions);
  if (isPlan) {
    drawPlanFields();
    schedulePreview();
  }
}

function selectedCards() {
  return list(state?.covered).filter((card) => draft.picks.has(cardUid(card)));
}

function skillLaneOptions(id, selected) {
  const turn = state?.track;
  const inward = turn?.curve ? (turn.direction === "left" ? -1 : 1) : 0;
  return selected.filter((card) => {
    if (cardKind(card) !== "lane") return false;
    const move = draft.moves.get(cardUid(card));
    if (id === "B09") return move?.when === "after";
    if (id === "Y20") return inward !== 0 && move?.direction === inward;
    return true;
  });
}

function skillCardOptions(id, selected) {
  if (id === "B04") return list(state.player?.discard).filter((card) => cardKind(card) !== "skill");
  if (id === "B11") return selected.filter((card) => ["speed", "lane", "recover"].includes(cardKind(card)));
  if (["Y04", "Y20", "B09"].includes(id)) return skillLaneOptions(id, selected);
  const speeds = selected.filter((card) => cardKind(card) === "speed");
  if (id === "Y12") {
    const minimum = Math.min(...speeds.map((card) => number(card.speed)));
    return speeds.length < 2 ? [] : speeds.filter((card) => number(card.speed) === minimum);
  }
  return speeds;
}

function canTrimSpeed(selected) {
  const speeds = selected.filter((card) => cardKind(card) === "speed");
  return speeds.length === 1 && number(speeds[0].speed) >= 4;
}

function laneLimitFor(card, selected) {
  const uid = cardUid(card);
  const doubled = selected.some((skill) => {
    if (cardId(skill) !== "Y20") return false;
    const options = skillLaneOptions("Y20", selected);
    const preferred = draft.targets[cardUid(skill)]?.card_uid;
    const target = options.find((entry) => cardUid(entry) === preferred)
      || options.reduce((best, entry) => !best || number(entry.dice) > number(best.dice) ? entry : best, null);
    return cardUid(target) === uid;
  });
  const bonus = selected.filter((entry) => ["Y04", "U-SIDE"].includes(cardId(entry))).length;
  return number(card.lane, 1) * (doubled ? 2 : 1) + bonus;
}

function inwardDirection() {
  const direction = list(state?.track_all).find((segment) => segment.direction === "left" || segment.direction === "right")?.direction;
  return (direction || state?.track?.direction) === "right" ? 1 : -1;
}

function laneSpace(lane, direction) {
  return direction < 0 ? lane - 1 : 12 - lane;
}

function laneDirectionLabel(direction) {
  return (direction === inwardDirection() ? "向内环" : "向外环") + (direction < 0 ? "（左）" : "（右）");
}

function laneDirectionOptions(lane) {
  const inward = inwardDirection();
  return [inward, -inward].map((direction) => ({
    value: direction, label: laneDirectionLabel(direction), disabled: laneSpace(lane, direction) < 1,
  }));
}

function defaultLaneDirection(lane) {
  const inward = inwardDirection();
  return laneSpace(lane, inward) > 0 ? inward : -inward;
}

function prepareLaneMoves(selected, cards) {
  let lane = number(myHorse()?.lane, 1);
  const starts = new Map();
  const sidestepLanes = {};
  for (const uid of cards.keys()) {
    if (!draft.moves.has(uid)) draft.moves.set(uid, { direction: inwardDirection(), steps: null, when: "before" });
    if (!draft.moveOrder.includes(uid)) draft.moveOrder.push(uid);
  }
  for (const when of ["before", "after"]) {
    for (const uid of draft.moveOrder) {
      const move = draft.moves.get(uid);
      if (move.when !== when) continue;
      starts.set(uid, lane);
      if (!laneSpace(lane, move.direction)) move.direction = defaultLaneDirection(lane);
      const maximum = Math.min(laneSpace(lane, move.direction), laneLimitFor(cards.get(uid), selected));
      move.steps = move.steps === null ? maximum : Math.min(move.steps, maximum);
      lane += move.direction * move.steps;
    }
    if (when === "before") {
      sidestepLanes.before = lane;
      if (draft.sidestep?.when === "before") {
        if (laneSpace(lane, draft.sidestep.direction)) lane += draft.sidestep.direction;
        else draft.sidestep = null;
      }
    }
  }
  for (const card of selected.filter((entry) => cardId(entry) === "Y16")) {
    const uid = cardUid(card);
    const target = draft.targets[uid] ||= {};
    starts.set(uid, lane);
    if (!target.direction || !laneSpace(lane, target.direction)) target.direction = defaultLaneDirection(lane);
    lane += target.direction;
  }
  // 同一时点先走普通换线。末置穿花步还排在技能换道之后、起跑并道之前。
  sidestepLanes.after = lane - (draft.sidestep?.when === "before" ? draft.sidestep.direction : 0);
  return { starts, sidestepLanes };
}

function sidestepField(lanes, blocked) {
  const options = [{ value: "", label: "不换道，只取速度" }];
  for (const when of ["before", "after"]) {
    for (const item of laneDirectionOptions(lanes[when])) {
      options.push({
        value: when + "/" + item.value,
        label: (when === "before" ? "前进前" : "前进后") + " · " + item.label + " 1 道",
        disabled: item.disabled || blocked,
      });
    }
  }
  const value = draft.sidestep ? draft.sidestep.when + "/" + draft.sidestep.direction : "";
  if (!options.some((item) => item.value === value && !item.disabled)) draft.sidestep = null;
  const select = selector(options, draft.sidestep ? value : "", "穿花步换道", (choice) => {
    const [when, direction] = choice.split("/");
    draft.sidestep = when ? { when, direction: Number(direction) } : null;
    if (draft.sidestep) draft.save = false;
    drawPlanFields();
    schedulePreview();
  });
  select.id = "trial-sidestep";
  const box = make("div");
  box.append(field("穿花步 · 每轮至多一次", select), make("p", blocked
    ? "直路放步要求本轮不换道。"
    : "同一时点先走普通换线，再走穿花步。换道会取消省耐跟跑，仍受占位和妨害影响。", "muted"));
  return box;
}

function drawPlanFields() {
  const out = byId("plan-fields");
  if (!out) return;
  const selected = selectedCards();
  const laneCards = selected.filter((card) => cardKind(card) === "lane");
  const current = new Map(laneCards.map((card) => [cardUid(card), card]));
  draft.moveOrder = draft.moveOrder.filter((uid) => current.has(uid));
  const canStep = state.role_trial && selected.some((card) => cardId(card) === "SC");
  const blocked = canStep && selected.some((card) => cardId(card) === "Y21");
  if (!canStep || blocked) draft.sidestep = null;
  const { starts, sidestepLanes } = prepareLaneMoves(selected, current);
  out.replaceChildren();
  if (laneCards.length) {
    const lanes = make("div");
    lanes.append(withHelp(make("h3", "换线顺序"), "lane"));
    for (const [index, uid] of draft.moveOrder.entries()) {
      const card = current.get(uid);
      const move = draft.moves.get(uid);
      const lane = starts.get(uid);
      const laneLimit = Math.min(laneLimitFor(card, selected), laneSpace(lane, move.direction));
      const saveMove = (property, value) => {
        move[property] = value;
        drawPlanFields();
        schedulePreview();
      };
      const row = make("div", undefined, "move-row");
      row.append(
        make("strong", cardName(card)),
        field("发生时点", selector([{ value: "before", label: "前进之前" }, { value: "after", label: "前进之后" }], move.when, cardName(card) + "时点", (value) => saveMove("when", value))),
        field("方向", selector(laneDirectionOptions(lane), move.direction, cardName(card) + "方向", (value) => saveMove("direction", Number(value)))),
        field("道数", selector(Array.from({ length: Math.max(number(card.lane, 1), laneLimit) }, (_, i) => ({
          value: i + 1, label: i + 1, disabled: i + 1 > laneLimit,
        })), move.steps, cardName(card) + "道数", (value) => saveMove("steps", Number(value)))),
      );
      const orderButtons = make("div", undefined, "toolbar");
      for (const dir of [-1, 1]) {
        const change = button(dir === -1 ? "上移" : "下移", () => {
          const other = index + dir;
          [draft.moveOrder[index], draft.moveOrder[other]] = [draft.moveOrder[other], draft.moveOrder[index]];
          drawPlanFields();
          schedulePreview();
        }, undefined, index + dir < 0 || index + dir >= draft.moveOrder.length);
        change.setAttribute("aria-label", cardName(card) + (dir === -1 ? "上移" : "下移"));
        orderButtons.append(change);
      }
      row.append(orderButtons);
      lanes.append(row);
    }
    out.append(lanes);
  }
  if (canStep) out.append(sidestepField(sidestepLanes, blocked));
  const root = make("div");
  root.id = "root-fields";
  const opening = make("div");
  opening.id = "opening-shift-fields";
  out.append(root, opening);
  drawRootFields();
  drawOpeningShiftFields();
  drawRecoveryValues();
  for (const card of selected) {
    const target = drawSkillTarget(card, selected, starts.get(cardUid(card)));
    if (target) out.append(target);
  }
  if (selected.some((card) => cardId(card) === "Y13")) {
    out.append(make("p", "押上余力需要在准备回复后支付 2 点基础耐力。耐受牌不能代付。", "muted"));
  }
  if (selected.some((card) => cardId(card) === "Y03")) {
    const distance = make("input");
    distance.type = "number";
    distance.min = "0";
    distance.step = "1";
    distance.placeholder = "留空表示尽量走";
    distance.value = draft.distance;
    distance.addEventListener("input", () => {
      draft.distance = distance.value;
      schedulePreview();
    });
    out.append(field("自由步幅 · 计划前进（并道扣费后）", gameControl(distance)));
  }
}

function drawRootFields() {
  const elem = byId("root-fields");
  if (!elem) return;
  const current = previewIsCurrent ? preview : null;
  const hasSpeed = selectedCards().some((card) => cardKind(card) === "speed");
  const independent = draft.rootMode === "independent";
  const independentMax = hasSpeed ? number(current?.independent_root_max) : 0;
  const head = withHelp(make("h3", "根性与省耐"), "guts");
  const fields = make("div", undefined, "choice-row");
  if (state.round >= 15 && state.round <= 18) {
    const modes = [
      { value: "follow", label: "借势或省耐" },
      { value: "independent", label: "独立冲刺", disabled: independentMax < 2 },
    ];
    fields.append(field("根性方式", selector(modes, draft.rootMode, "根性方式", (value) => {
      draft.rootMode = value;
      draft.rootSource = "";
      draft.root = 0;
      if (value === "independent") draft.save = false;
      schedulePreview();
    })));
  }

  const available = list(preview?.root_options);
  const chosen = available.find((entry) => String(entry.id) === draft.rootSource);
  if (!independent) {
    const options = available.map((entry) => {
      const badge = horseNumber(entry);
      const prefix = badge === undefined ? "" : badge + "号 · ";
      const name = horseId(entry) === humanId() ? "你" : prefix + (entry.name || entry.id);
      const afterAction = entry.q ? "参照 " + entry.q + " 格" : "本轮无可借参照";
      const reference = entry.acted === false ? "尚未行动" : afterAction;
      return { value: entry.id, label: name + " · 轮初目标 · " + reference, disabled: !current || !hasSpeed || !entry.max_root };
    });
    if (draft.rootSource && !chosen) options.push({ value: draft.rootSource, label: "原前马需要重新确认", disabled: true });
    fields.append(field("根性参照", selector([{ value: "", label: "不借势" }, ...options], draft.rootSource, "根性参照", (value) => {
      draft.rootSource = value;
      const source = available.find((entry) => String(entry.id) === value);
      draft.root = value ? Math.min(number(source?.max_root), draft.root || 1) : 0;
      if (value) draft.save = false;
      schedulePreview();
    })));
  }
  const maxRoot = independent ? independentMax : current && hasSpeed ? number(chosen?.max_root) : 0;
  const amounts = independent ? [0, 2, 4] : [0, 1, 2, 3, 4];
  const rootOptions = amounts.map((value) => ({
    value, label: independent && value ? value + " 点 · 前进加 " + value / 2 + " 格" : value + " 点",
    disabled: value > maxRoot,
  }));
  fields.append(field("投入根性", selector(rootOptions, draft.root, "投入根性", (value) => {
    draft.root = Number(value);
    if (draft.root) draft.save = false;
    else draft.rootSource = "";
    schedulePreview();
  })));

  const save = make("input");
  save.type = "checkbox";
  save.checked = draft.save;
  gameControl(save, !draft.save && (independent || current?.can_save !== true));
  save.addEventListener("change", () => {
    draft.save = save.checked;
    if (draft.save) {
      draft.rootSource = "";
      draft.root = 0;
    }
    schedulePreview();
  });
  const saveLabel = make("label", undefined, "check-label");
  saveLabel.append(save, make("span", "选择省耐跟跑"));
  const reasons = list(current?.save_unavailable_reasons);
  const explanation = independent ? "切回借势或省耐方式后可选省耐。"
    : !current ? "正在确认省耐条件。"
    : current.can_save ? "满足省耐条件。两项减骰会显示在预览里。"
    : reasons.join(" ") || "当前计划无法省耐。";
  const saveGuide = make("p", explanation, "muted");
  saveGuide.id = "save-guide";
  save.setAttribute("aria-describedby", saveGuide.id);
  elem.replaceChildren(head, fields, withHelp(saveLabel, "saving"), saveGuide);
}

function openingShiftLimit(current) {
  const remaining = number(myHorse()?.opening_shift_remaining);
  if (!current || draft.save || selectedCards().some((card) => cardId(card) === "Y21")) return 0;
  return Math.min(remaining, number(current.opening_shift_max), 2 * number(current.forward_before_opening_cost));
}

function drawOpeningShiftFields() {
  const elem = byId("opening-shift-fields");
  if (!elem) return;
  const horse = myHorse();
  const remaining = number(horse?.opening_shift_remaining);
  if (state.round < 1 || state.round > 3 || remaining <= 0) {
    elem.replaceChildren();
    elem.hidden = true;
    return;
  }
  elem.hidden = false;
  const maximum = openingShiftLimit(previewIsCurrent ? preview : null);
  const direction = laneDirectionLabel(horse.opening_shift_direction === -1 || horse.opening_shift_direction === "left" ? -1 : 1);
  const options = Array.from({ length: maximum + 1 }, (_, steps) => ({
    value: steps,
    label: steps ? direction + " " + steps + " 道 · 少走 " + Math.ceil(steps / 2) + " 格" : "本轮不使用",
  }));
  if (draft.openingShift > maximum) options.push({ value: draft.openingShift, label: "当前并道额度待确认", disabled: true });
  const control = selector(options, draft.openingShift, "末置并道", (value) => {
    draft.openingShift = Number(value);
    schedulePreview();
  });
  elem.replaceChildren(
    withHelp(make("h3", "起跑并道"), "opening"),
    make("p", "剩 " + remaining + "／" + number(horse.opening_shift_initial, remaining) + " 道。可分轮使用，第三轮结束时到期。", "muted"),
    field("末置并道", control),
    make("p", "每并 2 道扣 1 格前进，向上取整。不占执行牌位，也不加骰。前进不足以支付时不能并道。", "muted"),
    make("p", "并道排在所有动作之后，逐道检查占位。承诺后扣费并用掉额度，受阻或被妨害取消时照付。", "muted"),
  );
}

function redSkillTargets(id) {
  const snapshot = state.round_snapshot || {};
  const own = snapshot[humanId()];
  if (!own) return [];
  return list(state.horses).filter((horse) => {
    const pid = horseId(horse);
    const start = snapshot[pid];
    if (pid === humanId() || horse.acted || !start || Math.abs(start.lane - own.lane) > 1) return false;
    const gap = own.x - start.x;
    if (id !== "R03") return Math.abs(gap) <= 4;
    return gap > 0 && gap <= 6 && !Object.values(snapshot).some((position) => (
      position.lane === own.lane && position.x > start.x && position.x < own.x
    ));
  });
}

function drawSkillTarget(card, selected, startLane) {
  const id = cardId(card);
  const cardTargetLabels = {
    Y02: "选择一张执行的速度牌",
    Y04: "自动选择印面骰最高的换线牌",
    Y12: "自动选择最低速牌，同速可另选",
    Y20: "自动选择向内的普通换线",
    B04: "只回复，不置顶",
    B09: "自动选择前进之后的普通换线",
    B11: "只回复，不置顶",
  };
  if (!Object.hasOwn(cardTargetLabels, id) && !["Y16", "B10", "B13", "R01", "R02", "R03"].includes(id)) return null;
  const uid = cardUid(card);
  const value = draft.targets[uid] || {};
  const row = make("div", undefined, "choice-row");
  const update = (name, selection) => {
    draft.targets[uid] ||= {};
    if (selection === "") delete draft.targets[uid][name];
    else draft.targets[uid][name] = selection;
    if (id === "Y20" || id === "Y16") drawPlanFields();
    schedulePreview();
  };
  if (Object.hasOwn(cardTargetLabels, id)) {
    const eligible = skillCardOptions(id, selected);
    const options = eligible.map((entry) => ({ value: cardUid(entry), label: cardName(entry) + " · " + cardId(entry) }));
    const label = cardName(card) + "的牌";
    const selectedUid = options.some((option) => option.value === value.card_uid) ? value.card_uid : "";
    row.append(field(label, selector([{ value: "", label: cardTargetLabels[id] }, ...options], selectedUid, label, (choice) => update("card_uid", choice))));
    if (!options.length && id === "Y12") row.append(make("p", "至少选两张普通速度牌。", "muted"));
    if (!options.length && id === "Y20") row.append(make("p", "在弯道将一张普通换线牌设为向内。选中后可在上方调整道数。", "muted"));
    if (!options.length && id === "B09") row.append(make("p", "想减骰时，把普通换线移到前进之后。", "muted"));
  } else if (id === "Y16") {
    const label = cardName(card) + " · 最后加换一道";
    row.append(field(label, selector(laneDirectionOptions(startLane), value.direction, label, (choice) => update("direction", Number(choice)))));
  } else if (id === "B10") {
    const label = cardName(card) + "的耐受牌";
    const options = list(myHorse()?.tolerance).filter((entry) => number(entry.used) > 0).map((entry) => ({
      value: cardUid(entry.card), label: cardName(entry.card) + " · 已承接 " + entry.used + " 点",
    }));
    const optionsWithDefault = [{ value: "", label: options.length ? "自动清除已承接最多的一张" : "暂无可清理的临时耐受" }, ...options];
    const selectedUid = options.some((option) => option.value === value.tolerance_uid) ? value.tolerance_uid : "";
    row.append(field(label, selector(optionsWithDefault, selectedUid, label, (choice) => update("tolerance_uid", choice))));
  } else if (id === "B13") {
    const trim = make("input");
    trim.type = "checkbox";
    const canTrim = canTrimSpeed(selected);
    gameControl(trim, !canTrim);
    trim.checked = canTrim && value.trim === true;
    trim.addEventListener("change", () => update("trim", trim.checked));
    const label = make("label", undefined, "check-label");
    label.append(trim, make("span", cardName(card) + " · 少前进一格，最多减两颗该牌印面骰"));
    row.append(label);
    if (!canTrim) row.append(make("p", "只执行一张牌面至少 4 格的普通速度牌时可选择调步。", "muted"));
  } else {
    const ownStart = state.round_snapshot?.[humanId()];
    const options = redSkillTargets(id).map((horse) => ({ value: horseId(horse), label: runnerLabel(horse) }));
    const label = cardName(card) + "的对象";
    const prompt = id === "R03" ? "选择轮初能向你借势的未行动后马" : "选择轮初四格内同道或邻道的未行动马";
    row.append(field(label, selector([{ value: "", label: prompt }, ...options], value.horse, label, (choice) => update("horse", choice))));
    if (id === "R01") {
      const lanes = ownStart ? [ownStart.lane - 1, ownStart.lane, ownStart.lane + 1].filter((lane) => lane >= 1 && lane <= 12) : [];
      row.append(field("施压跑线", selector([{ value: "", label: "选择跑线" }, ...lanes.map((lane) => ({ value: lane, label: "第 " + lane + " 道" }))], value.lane, "施压跑线", (choice) => update("lane", choice === "" ? "" : Number(choice)), !options.length)));
    }
  }
  return row;
}

function makePlan() {
  const picked = [...draft.picks];
  const selected = selectedCards();
  const targets = {};
  for (const card of selected) {
    const uid = cardUid(card);
    const id = cardId(card);
    if (!draft.targets[uid]) continue;
    const target = { ...draft.targets[uid] };
    if (target.card_uid && !skillCardOptions(id, selected).some((entry) => cardUid(entry) === target.card_uid)) {
      delete target.card_uid;
    }
    if (id === "B10" && target.tolerance_uid && !list(myHorse()?.tolerance).some((entry) => (
      number(entry.used) > 0 && cardUid(entry.card) === target.tolerance_uid
    ))) delete target.tolerance_uid;
    if (id === "B13" && !canTrimSpeed(selected)) delete target.trim;
    if (["R01", "R02", "R03"].includes(id) && !redSkillTargets(id).some((horse) => horseId(horse) === target.horse)) delete target.horse;
    if (Object.keys(target).length) targets[uid] = target;
  }
  return {
    execute: picked,
    ...(draft.sidestep ? { sidestep: draft.sidestep } : {}),
    moves: draft.moveOrder.filter((uid) => draft.picks.has(uid)).map((uid) => ({ uid, ...draft.moves.get(uid) })),
    root_mode: draft.rootMode,
    root_source: draft.rootMode === "follow" && draft.root > 0 ? draft.rootSource || null : null,
    root: draft.root,
    save: draft.save,
    opening_shift: draft.openingShift,
    targets,
    distance: selected.some((card) => cardId(card) === "Y03") && draft.distance !== "" ? Number(draft.distance) : null,
  };
}

function reconcilePlanAvailability(result) {
  let changed = false;
  if (draft.save && result.can_save === false) {
    draft.save = false;
    changed = true;
  }
  if (draft.root && Array.isArray(result.root_options)) {
    const source = result.root_options.find((entry) => entry.id === draft.rootSource);
    const maximum = draft.rootMode === "independent" ? number(result.independent_root_max) : number(source?.max_root);
    const hasSpeed = selectedCards().some((card) => cardKind(card) === "speed");
    if (!hasSpeed || draft.root > maximum) {
      draft.root = 0;
      draft.rootSource = "";
      changed = true;
    }
  }
  if (draft.openingShift && Number.isFinite(result.opening_shift_max) && draft.openingShift > openingShiftLimit(result)) {
    draft.openingShift = 0;
    changed = true;
  }
  return changed;
}

function schedulePreview() {
  haltPreview();
  previewIsCurrent = false;
  drawRecoveryValues();
  drawRootFields();
  drawOpeningShiftFields();
  drawPreview();
  if (state?.phase !== "plan" || inFlight) return;
  const plan = makePlan();
  const epoch = previewEpoch;
  const previous = byId("plan-preview");
  if (previous) previous.setAttribute("aria-busy", "true");
  previewTimer = setTimeout(async () => {
    previewController = new AbortController();
    try {
      const response = await api({ action: "preview", plan }, previewController.signal);
      if (previewEpoch !== epoch || state.phase !== "plan") return;
      preview = response.preview || { valid: false, errors: [response.error || "本次预览未能完成。"] };
      if (reconcilePlanAvailability(preview)) {
        schedulePreview();
        return;
      }
      previewPlan = plan;
      previewIsCurrent = true;
      drawRootFields();
      drawOpeningShiftFields();
      drawRecoveryValues();
      drawPreview();
      drawBoard();
    } catch (error) {
      if (error.name === "AbortError" || epoch !== previewEpoch) return;
      preview = { valid: false, errors: ["不能预览：" + asText(error)] };
      previewIsCurrent = true;
      drawRootFields();
      drawOpeningShiftFields();
      drawPreview();
    }
  }, 130);
}

function drawPreview() {
  const out = byId("plan-preview");
  if (!out) return;
  out.setAttribute("aria-busy", String(!previewIsCurrent));
  const heading = out.firstElementChild;
  if (heading?.classList.contains("help-heading")) {
    while (out.lastElementChild !== heading) out.lastElementChild.remove();
  } else {
    out.replaceChildren(withHelp(make("h3", "掷骰前预览"), "penalty"));
  }
  const commit = byId("commit-plan");
  if (commit) gameControl(commit, !(previewIsCurrent && preview?.valid && previewPlan));
  if (!previewIsCurrent || !preview) {
    out.append(make("p", "正在计算当前计划。", "muted"));
    return;
  }
  const fields = make("dl");
  const openingCost = number(preview.opening_shift_cost);
  for (const [label, value] of [
    [draft.save ? "基础骰（减免前）" : "基础骰", preview.base_dice],
    ["省耐减基础骰", draft.save ? preview.save_base_dice : null],
    ["省耐减牌面额外骰", draft.save ? preview.save_card_dice : null],
    ["总行动骰", preview.dice],
    ["普通速度", preview.ordinary_speed],
    ...(state.role_trial ? trialBonuses() : []),
    ["并道扣费前的前进上限", openingCost ? preview.forward_before_opening_cost : null],
    ["并道扣除前进", openingCost || null],
    [openingCost ? "扣费后计划前进" : "合并前进", preview.forward],
    ["根性追加前进", preview.root_bonus || null],
    ["准备后退", preview.retreat || null], ["实际可回复耐力", preview.effective_heal ?? preview.heal],
    ["准备时支付耐力", preview.stamina_cost || null],
    ["清除临耐命中", preview.cleared_tolerance_hits || null],
    ["承诺消耗并道额度", preview.opening_shift_spent || null],
  ]) {
    if (value !== undefined && value !== null && typeof value !== "object") {
      const caption = make("dt");
      if (label === "实际可回复耐力" && helpTopic("recovery")) {
        caption.append(withHelp(make("span", label), "recovery"));
      } else {
        caption.textContent = label;
      }
      fields.append(caption, make("dd", value));
    }
  }
  out.append(fields);
  const end = routePoint(preview.end);
  if (Number.isFinite(end.x) && Number.isFinite(end.lane)) {
    const stops = previewPoints(preview, myHorse()).map((stop) => stop.lane + " 道第 " + stop.x + " 格");
    out.append(make("p", "路线 " + stops.join(" → "), "preview-route"));
  }
  if (list(preview.route).some((action) => action.source === "skill" && action.kind === "lane")) {
    out.append(make("p", "路线包含技能换线，仍检查占位并受换线妨害。", "muted"));
  }
  out.append(make("p", "每次未承接的命中产生 3 点妨害，从路线末尾往前扣。取消一整段换线用 2 点，削减前进每格用 1 点。", "muted"));
  for (const [values, className] of [[list(preview.errors), "preview-errors"], [list(preview.warnings), "preview-warnings"]]) {
    if (values.length) {
      const items = make("ul", undefined, className);
      for (const value of values) items.append(make("li", asText(value)));
      out.append(items);
    }
  }
  if (preview.valid) out.append(make("p", "可以承诺。实跑仍以实际骰子和占位为准。", "preview-valid"));
}

function drawVouchers() {
  const vouchers = list(state?.player?.vouchers);
  const unique = state?.player?.unique_voucher;
  byId("vouchers-panel").hidden = (!vouchers.length && !unique) || ["setup", "skill_draft", "finished"].includes(state?.phase);
  const out = byId("vouchers");
  out.replaceChildren();
  if (unique?.card) {
    const row = make("div", undefined, "voucher-row unique-voucher-row");
    const summary = make("div");
    summary.append(make("h3", "固有凭证 · " + cardName(unique.card)), make("p", describeCard(unique.card)));
    const status = unique.used ? "已洗入抽牌堆"
      : unique.unavailable_reason || "兑换后随机洗匀抽牌堆。要保留学习牌在堆顶，可以先兑换固有。";
    const use = button(unique.used ? "已兑换" : "洗入固有技能", () => dispatch("redeem_unique"), undefined, !unique.can_redeem);
    use.id = "redeem-unique";
    row.append(summary, make("span", status, "muted"), use);
    out.append(row);
  }
  if (state?.phase === "plan" && state.player?.pending_heal) {
    out.append(make("p", "已安排准备回复 " + state.player.pending_heal + " 点耐力。预览已计入。", "muted"));
  }
  for (const voucher of vouchers) {
    const row = make("div", undefined, "voucher-row");
    const summary = make("div");
    summary.append(make("h3", asText(voucher.label || voucher.event_id || voucher.id)));
    const detail = voucher.queued ? "已安排在准备时兑现" : voucher.used ? "已兑现"
      : voucher.skill_id ? "已选技能 " + skillLabel(voucher.skill_id)
      : voucher.result || (voucher.amount ? "幅度 " + voucher.amount : "");
    if (detail) summary.append(make("p", asText(detail)));
    if (!voucher.used && !voucher.queued && voucher.unavailable_reason) summary.append(make("p", voucher.unavailable_reason, "muted"));
    row.append(summary);
    const kind = String(voucher.kind || "");
    const replacing = kind === "replace" || (list(voucher.targets).length > 0 && kind !== "delete");
    const deleting = ["delete", "remove", "trim"].includes(kind);
    const eligible = new Set(list(voucher.eligible_target_uids));
    const targets = (replacing ? list(state.covered) : deleting ? list(state.player?.cleanup_cards) : [])
      .filter((entry) => eligible.has(cardUid(entry)));
    const candidates = targets.map((entry) => ({ value: cardUid(entry), label: cardName(entry) + " · " + cardId(entry) }));
    const use = button(voucher.queued ? "等待结算" : voucher.used ? "已兑现" : "兑现", () => {
      const fields = { voucher_id: voucher.id };
      if (targetSelect?.value) fields.target_uid = targetSelect.value;
      dispatch("voucher", fields);
    }, undefined, !voucher.can_redeem || ((replacing || deleting) && !candidates.length));
    let targetSelect = null;
    if ((replacing || deleting) && !voucher.used) {
      targetSelect = selector(candidates.length ? candidates : [{ value: "", label: "当前没有可用目标" }], candidates[0]?.value || "", "凭证目标", () => {}, !voucher.can_redeem);
      row.append(targetSelect);
    } else {
      row.append(make("span"));
    }
    row.append(use);
    out.append(row);
  }
}

function drawCleanup(out) {
  const result = state.last_result || {};
  const outcome = result.actual || result.end || {};
  const details = make("div", undefined, "preview");
  details.append(make("h3", "本人的实际动作"));
  if (Array.isArray(result.rolls)) {
    details.append(make("p", result.rolls.length ? "骰子 " + result.rolls.join("、") : "这次无需掷骰。"));
  }
  const position = routePoint(outcome);
  if (Number.isFinite(position.x) && Number.isFinite(position.lane)) {
    details.append(make("p", "落在第 " + position.lane + " 道第 " + position.x + " 格" +
      (outcome.net === undefined ? "" : " · 净移动 " + outcome.net + " 格") +
      (outcome.overflow === undefined ? "" : " · 溢出 " + outcome.overflow + " 次")));
  }
  const notes = list(result.log).map(asText);
  if (notes.length) {
    const items = make("ul");
    for (const note of notes) items.append(make("li", note));
    details.append(items);
  }
  out.append(details);
  const deletion = list(state.player?.vouchers).some((voucher) => voucher.kind === "delete" && voucher.can_redeem);
  if (deletion && list(state.player?.cleanup_cards).length) {
    out.append(make("p", "可以在下方养成凭证里选择本轮弃置的基础操作牌并移出。", "muted"));
  }
  const actions = make("div", undefined, "form-actions");
  actions.append(button("继续电脑行动与场地结算", () => dispatch("continue"), "primary"));
  out.append(actions);
}

function drawFinish(out) {
  const horses = list(state.horses).slice().sort((a, b) => number(b.x) - number(a.x));
  const ranking = make("ol", undefined, "finish-order");
  let rank = 1;
  for (const [index, horse] of horses.entries()) {
    if (index === 0 || number(horse.x) !== number(horses[index - 1].x)) rank = index + 1;
    const tied = horses.filter((entry) => number(entry.x) === number(horse.x)).length > 1;
    const type = horseId(horse) === humanId() ? "（你）" : state.rivals ? (horse.pacer ? "（陪跑）" : "（" + rivalStyle(horse) + "）") : "";
    ranking.append(make("li", "第 " + rank + " 名" + (tied ? "（并列）" : "") + " · " + runnerLabel(horse) + type));
  }
  out.append(ranking);
  const actions = make("div", undefined, "form-actions");
  actions.append(button("开另一场", () => {
    setupVisible = true;
    updateSetup();
    byId("setup-panel").scrollIntoView({ block: "nearest" });
  }, "primary"));
  if (state.role_trial) actions.append(button("沿用本局种子做对照", repeatTrial));
  out.append(actions);
}

byId("show-setup").addEventListener("click", () => {
  setupVisible = !setupVisible;
  updateSetup();
  if (!byId("setup-panel").hidden) byId("role-choice").focus();
});
byId("role-choice").addEventListener("change", () => {
  drawRoleDescription();
  updateSetupAvailability();
});
byId("npc-count").addEventListener("input", updateFieldCount);
byId("seed").addEventListener("input", updateSetupAvailability);
byId("setup-form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (inFlight || !byId("setup-form").checkValidity()) return;
  const fields = state.rivals
    ? { role: byId("role-choice").value, rival_count: Number(byId("rival-count").value) }
    : { role: byId("role-choice").value, npc_mode: byId("initial-npc-mode").value, npc_count: byId("npc-count").valueAsNumber };
  if (state.role_trial) fields.variant = byId("trial-variant").value;
  if (byId("seed").value !== "") fields.seed = Number(byId("seed").value);
  dispatch("new_game", fields);
});
byId("practice-npc-mode").addEventListener("change", (event) => dispatch("npc_mode", { mode: event.target.value }));
byId("director-buttons").addEventListener("click", (event) => {
  const target = event.target.closest("button[data-director]");
  if (target) dispatch("director", { kind: target.dataset.director });
});
byId("undo").addEventListener("click", () => dispatch("undo"));
byId("export-save").addEventListener("click", () => dispatch("save"));
byId("export-log").addEventListener("click", exportOperationLog);
byId("import-save").addEventListener("click", () => byId("save-file").click());
byId("save-file").addEventListener("change", async (event) => {
  const file = event.target.files[0];
  event.target.value = "";
  if (!file || inFlight) return;
  try {
    const snapshot = JSON.parse(await file.text());
    await dispatch("load", { snapshot });
  } catch {
    notice("无法读取这个存档。请选择试玩界面导出的 JSON 文件。");
  }
});
byId("show-pile-details").addEventListener("change", drawPiles);
initHelp();

api().then((response) => {
  if (response.state) adopt(response.state);
  if (response.error) notice(asText(response.error));
}).catch((error) => notice("未能连接比赛服务：" + asText(error)));
