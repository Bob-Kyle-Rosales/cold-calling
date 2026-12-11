const $ = selector => document.querySelector(selector);
const $$ = selector => [...document.querySelectorAll(selector)];
const prefix = "creator-finder:";
const hosts = {
  YouTube: ["youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"],
  TikTok: ["tiktok.com", "www.tiktok.com", "m.tiktok.com", "vm.tiktok.com", "vt.tiktok.com"],
  Instagram: ["instagram.com", "www.instagram.com"],
};
const previousEmailFooter = /\n\nBest,\nCharlyyy\n\n—\n\nCharlyyy \| 📧 [^\s@]+@medal\.tv\nGrowth @ Medal \| https:\/\/medal\.tv\/$/;
const previousEmailSubject = "Paid creator campaign with Medal and Status";
const templateFields = { dm: $("#dm-template"), subject: $("#email-subject"), email: $("#email-template") };
const activeCampaignInput = $("#active-campaign");
const editCampaignInput = $("#template-campaign");
const draftCampaignInput = $("#draft-campaign");
const campaignForm = $("#campaign-form");
const campaigns = new Map();
let selectedCampaign = "";
let editingCampaign = "";
const earlierStatuses = new Map();
const emptyStatuses = new Map();
let campaignStatuses = new Map();
let joinedCreators = [];
const contactedScope = $("#contacted-scope");
const searchButton = $("#search-button");
const queryInput = $("#query");
const topicFilter = $("#topic-filter");
const englishAudioFilter = $("#english-audio-filter");
const outreachFilter = $("#outreach-filter");
let offTopicMatches = [];
const outreachViewButtons = $$("[data-outreach-view]");
const creatorLookup = $("#creator-lookup");
const archiveButton = $("#show-saved");
const sidebar = $("#workspace-sidebar");
const sidebarToggle = $("#toggle-sidebar");
const filterToggle = $("#open-filters");
const advancedFilters = $("#advanced-filters");
const moreTopic = $("#more-topic");
const moreButtons = { YouTube: $("#youtube-more-button"), Instagram: $("#instagram-more-button") };
const moreStatus = $("#more-status");
const tiktokMore = $("#tiktok-more-link");
const pageSize = 10;
const youtubePageBudget = 3;
const draftDialog = $("#draft-dialog");
const draftTopic = $("#draft-topic");
const draftTopicInput = $("#draft-topic-input");
const draftPersonalNote = $("#draft-personal-note");
const draftBody = $("#draft-body");
const destination = $("#open-destination");
const copyStatus = $("#copy-status");
const filledDraftButton = $("#open-filled-draft");
const gmailDraftStatus = $("#gmail-draft-status");
const markDialog = $("#mark-dialog");
const emailDialog = $("#creator-email-dialog");
const emailForm = $("#creator-email-form");
const emailInput = $("#creator-email-input");
const emailError = $("#creator-email-error");
let ignoredByCreator = new Map();
let emailByCreator = new Map();
let outreachCreators = new Map();
const markInputs = { email: $("#mark-email"), dm: $("#mark-dm") };
let saved = [];
let manual = [];
let importedProfiles = [];
let earlierResults = [];
let earlierResultsRequest;
let earlierResultsError = "";
let campaignRoster = null;
let campaignRosterRequest;
let campaignRosterError = "";
const rosterEmailHashes = new Map();
let rosterRenderQueued = false;
const sheetDedupe = $("#sheet-dedupe");
sheetDedupe.checked = readStore("hideSheetDuplicates", true);
let results = [];
let showSaved = false;
let outreachView = "";
let platform = "";
let search = null;
let displayedSearchId = null;
let pagingSearch = null;
let youtubeOverflow = new Set();
let youtubeBatchKnown;
let searchBusy = false;
let resultPage = 1;
let findResult = null;
let draft = null;
let gmailStatus;
let gmailDraftPending = false;
let message = "";
let statusRequest;
let markContext;
let markRequest;
let emailContext;
const refreshedSelects = ".row-actions, #topic-filter, #more-topic";
const supportsOpenSelect = CSS.supports("selector(select:open)");
let deferredRender = null;
let renderOnSelectExit = false;

function readStore(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(prefix + key)) ?? fallback;
  } catch {
    return fallback;
  }
}

function writeStore(key, value) {
  try {
    localStorage.setItem(prefix + key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

function removePreviousEmailFooter(body) {
  if (typeof body !== "string") return body;
  const normalized = body.replace(/\r\n/g, "\n").trimEnd();
  return previousEmailFooter.test(normalized) ? normalized.replace(previousEmailFooter, "") : body;
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function secureUrl(value, domains) {
  try {
    const url = new URL(value);
    if (url.protocol === "https:" && !url.username && !url.password && !url.port && domains.includes(url.hostname)) return url;
  } catch {
    // A manually entered URL may be incomplete.
  }
  return null;
}

function external(text, url) {
  const link = el("a", text);
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

function displayPostTitle(title = "") {
  if (!title.includes("&")) return title;
  const decoder = document.createElement("textarea");
  return title.replace(/&(?:[a-z][a-z0-9]*|#\d+|#x[\da-f]+);/gi, entity => {
    decoder.innerHTML = entity;
    return decoder.textContent;
  });
}

function genericPostLabel(title, topics) {
  const wording = title.toLowerCase().replace(/\s+/g, " ").trim();
  if (wording === "view archived post") return "View archived post";
  if (/^(?:view matching content|view post|untitled(?: video)?|profile link)?$/.test(wording)) {
    return "View post";
  }
  const subject = wording.replace(/^archived /, "").replace(/ contents?$/, "");
  if (subject === "game" || topics.some(topic => topic.toLowerCase() === subject)) {
    return wording.startsWith("archived ") ? "View archived post" : "View post";
  }
  return "";
}

function importProfileKey(link) {
  const instagram = secureUrl(link, hosts.Instagram);
  if (instagram) return "Instagram:" + instagram.pathname.toLowerCase().replace(/\/$/, "");
  const tiktok = secureUrl(link, ["tiktok.com", "www.tiktok.com", "m.tiktok.com"]);
  const tiktokProfile = tiktok?.pathname.match(/^\/@[\w.]{1,100}\/?$/)?.[0];
  if (tiktokProfile) return "TikTok:" + tiktokProfile.toLowerCase().replace(/\/$/, "");
  const youtube = secureUrl(link, hosts.YouTube.filter(host => host !== "youtu.be"));
  if (!youtube) return "";
  try {
    const path = decodeURIComponent(youtube.pathname).match(/^\/(?:@[^/]+|(?:channel|user)\/[^/]+)/)?.[0];
    if (path) return "YouTube:" + (path.startsWith("/channel/") ? path : path.toLowerCase());
  } catch {
    return "";
  }
  return "";
}

function importProfileKeys(creator) {
  const keys = [importProfileKey(creator.profile)];
  if (creator.platform === "YouTube") {
    if (creator.handle?.startsWith("@")) keys.push("YouTube:/" + creator.handle.toLowerCase());
    if (creator.importPath) keys.push("YouTube:" + creator.importPath);
  }
  return keys.filter(Boolean);
}

function rosterProfileKey(link) {
  if (!link) return "";
  const url = /^https?:\/\//i.test(link) ? link.replace(/^http:/i, "https:") : "https://" + link;
  const instagram = secureUrl(url, hosts.Instagram);
  if (instagram) {
    const handle = instagram.pathname.match(/^\/(?:_u\/)?@?([\w.]+)\/?$/)?.[1];
    return handle ? "Instagram:/" + handle.toLowerCase() : "";
  }
  const tiktok = secureUrl(url, hosts.TikTok);
  const handle = tiktok?.pathname.match(/^\/@([\w.]+)(?:\/|$)/)?.[1];
  if (handle) return "TikTok:" + handle.toLowerCase();
  const youtube = secureUrl(url, hosts.YouTube);
  const customPath = youtube?.pathname.match(/^\/c\/[^/]+/)?.[0];
  if (customPath) return "YouTube:" + customPath.toLowerCase();
  return importProfileKey(url);
}

function rosterPostKey(link) {
  const instagram = secureUrl(link, hosts.Instagram);
  const instagramCode = instagram?.pathname.match(/^\/(?:p|reels?|tv)\/([\w-]+)\/?$/)?.[1];
  if (instagramCode) return "Instagram:" + instagramCode;
  const youtube = secureUrl(link, hosts.YouTube);
  if (!youtube) return "";
  const video = youtube.pathname === "/watch" ? youtube.searchParams.get("v")
    : youtube.hostname === "youtu.be" ? youtube.pathname.slice(1).replace(/\/$/, "")
    : youtube.pathname.match(/^\/(?:shorts|live)\/([\w-]+)\/?$/)?.[1];
  return video && /^[\w-]+$/.test(video) ? "YouTube:" + video : "";
}

function rosterEmail(creator) {
  return (creator.email || "").trim().toLowerCase();
}

function checkRosterEmail(email) {
  if (!email || !campaignRoster?.emailHashes.size || rosterEmailHashes.has(email)) return rosterEmailHashes.get(email);
  const pending = crypto.subtle.digest("SHA-256", new TextEncoder().encode(email)).then(bytes =>
    Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, "0")).join("")
  ).catch(() => "").then(hash => {
    rosterEmailHashes.set(email, hash);
    if (!rosterRenderQueued) {
      rosterRenderQueued = true;
      setTimeout(() => {
        rosterRenderQueued = false;
        render();
      }, 0);
    }
  });
  rosterEmailHashes.set(email, pending);
  return pending;
}

function listedOnCampaignRoster(creator) {
  if (!sheetDedupe.checked || !campaignRoster) return false;
  const keys = [rosterProfileKey(creator.profile)];
  if (creator.platform === "YouTube") keys.push(...importProfileKeys(creator));
  const handle = creator.handle?.replace(/^@/, "").toLowerCase();
  if (handle && creator.platform === "Instagram") keys.push("Instagram:/" + handle);
  if (handle && creator.platform === "TikTok") keys.push("TikTok:" + handle);
  return keys.some(key => campaignRoster.profiles.has(key)) || campaignRoster.handles.has(handle) ||
    creator.matches.some(match => campaignRoster.posts.has(rosterPostKey(match.url))) ||
    campaignRoster.emailHashes.has(rosterEmailHashes.get(rosterEmail(creator)));
}

function refreshCampaignRoster() {
  if (!sheetDedupe.checked) return Promise.resolve(true);
  if (campaignRosterRequest) {
    render();
    return campaignRosterRequest;
  }
  campaignRoster = null;
  campaignRosterError = "";
  campaignRosterRequest = api("/api/outreach-sheet/profiles").then(({ links, handles, emailHashes, sheetUrl, configured }) => {
    if (configured === false) {
      sheetDedupe.checked = false;
      sheetDedupe.disabled = true;
      return true;
    }
    const shortcut = $("#open-outreach-sheet");
    const url = secureUrl(sheetUrl, ["docs.google.com"]);
    shortcut.hidden = !url;
    if (url) shortcut.href = url.href;
    const keys = links.map(rosterProfileKey).filter(Boolean);
    const posts = links.map(rosterPostKey).filter(Boolean);
    if (links.length && !keys.length && !posts.length && !handles.length && !emailHashes.length) {
      throw new Error("The sheet returned no recognized creator identifiers.");
    }
    campaignRoster = { profiles: new Set(keys), posts: new Set(posts), handles: new Set(handles), emailHashes: new Set(emailHashes) };
    return true;
  }).catch(error => {
    campaignRosterError = error.message;
    return false;
  }).finally(() => {
    campaignRosterRequest = undefined;
    render();
  });
  render();
  return campaignRosterRequest;
}

async function checkSpreadsheetBeforeResults() {
  if (!sheetDedupe.checked) return true;
  if (campaignRosterRequest) await campaignRosterRequest;
  return await refreshCampaignRoster() || !sheetDedupe.checked;
}

function checkSpreadsheetOnTikTokClick(event) {
  if (event.type === "auxclick" && event.button !== 1) return;
  if (event.target.closest("a[href]")) checkSpreadsheetBeforeResults();
}

function tiktokSearchUrl(topic) {
  const url = new URL("https://www.tiktok.com/search");
  url.searchParams.set("q", topic);
  return url.href;
}

function renderTikTokSearches(query) {
  const topics = new Map();
  for (const entry of query.split(",")) {
    const topic = entry.trim().replace(/\s+/g, " ");
    const key = topic.toLowerCase();
    if (topic && !topics.has(key)) topics.set(key, topic);
  }
  const links = [...topics.values()].slice(0, 5).map(topic => {
    const link = external(topic, tiktokSearchUrl(topic));
    link.className = "button";
    link.setAttribute("aria-label", "Search TikTok for " + topic);
    return link;
  });
  $("#tiktok-topics").replaceChildren(...links);
  $("#tiktok-browser-search").hidden = !links.length;
}

function accountKey(creator) {
  if (creator.handle && creator.platform !== "YouTube") return creator.platform + ":" + creator.handle.toLowerCase();
  if (!creator.matches.length) return creator.id;
  try {
    return creator.platform + ":" + new URL(creator.profile).pathname.replace(/\/$/, "");
  } catch {
    return creator.id;
  }
}

function statusesFor(campaignId = selectedCampaign) {
  return campaignStatuses.get(campaignId) || emptyStatuses;
}

function wasContacted(id, statuses = statusesFor()) {
  const status = statuses.get(id);
  return Boolean(status?.email || status?.dm);
}

function contactKey(creator, statuses = statusesFor()) {
  return matchingCreatorKey(creator, key => wasContacted(key, statuses));
}

function matchingCreatorKey(creator, marked) {
  const id = accountKey(creator);
  if (marked(id)) return id;
  const account = id.slice(id.indexOf(":") + 1);
  if (creator.platform === "TikTok" || creator.platform === "Instagram") {
    const handle = account.replace(/^\/?@?/, "").toLowerCase();
    if (/^[\w.]+$/.test(handle)) {
      const prefix = creator.platform + ":";
      return [handle, "@" + handle, "/@" + handle, "/" + handle]
        .map(value => prefix + value).find(marked) || id;
    }
  }
  if (creator.platform === "YouTube" && account.startsWith("/channel/") && /^@[^/?#]+$/.test(creator.handle || "")) {
    const alias = "YouTube:/" + creator.handle;
    if (marked(alias)) return alias;
  }
  return id;
}

function hasAnyOutreach(id) {
  return wasContacted(id, earlierStatuses) || [...campaignStatuses.values()].some(statuses => wasContacted(id, statuses));
}

function legacyContact(id) {
  const separator = id.indexOf(":");
  const platform = id.slice(0, separator);
  const account = id.slice(separator + 1);
  const base = { YouTube: "www.youtube.com", TikTok: "www.tiktok.com", Instagram: "www.instagram.com" }[platform];
  const handle = account.replace(/^\/?@?/, "");
  let path = "";
  if (platform === "YouTube" && /^\/(?:@[^/]+|(?:channel|c|user)\/[^/]+)$/.test(account)) path = account;
  if (platform === "TikTok" && /^[\w.]+$/.test(handle)) path = "/@" + handle;
  if (platform === "Instagram" && /^[\w.]+$/.test(handle)) path = "/" + handle + "/";
  const profile = path ? secureUrl("https://" + base + path, hosts[platform])?.href : "";
  return { id, platform, profile, name: ignoredByCreator.get(id) || account, matches: [] };
}

function mergeCreators(creators) {
  const merged = new Map();
  for (const creator of creators) {
    const id = accountKey(creator);
    const entry = merged.get(id);
    if (!entry) {
      merged.set(id, structuredClone(creator));
      continue;
    }
    for (const field of ["dm", "contactCheck"]) entry[field] ||= creator[field];
    entry.emailLookup ||= creator.emailLookup;
    entry.profileTopic ||= creator.profileTopic;
    entry.audienceCount ??= creator.audienceCount;
    if (!entry.email && creator.email) {
      entry.email = creator.email;
      entry.emailSource = creator.emailSource;
      entry.emailSourceUrl = creator.emailSourceUrl;
    }
    for (const match of creator.matches) {
      const current = entry.matches.find(item => item.id === match.id || item.url === match.url);
      if (current) {
        current.topics = [...new Set([...current.topics, ...match.topics])];
        current.audioLanguage ||= match.audioLanguage;
      } else {
        entry.matches.push(structuredClone(match));
      }
    }
  }
  return [...merged.values()];
}

function outreachButton(creator, matches, channel) {
  const isEmail = channel === "email";
  const logo = isEmail ? "gmail" : creator.platform.toLowerCase();
  const name = isEmail ? "Gmail" : creator.platform + " DM";
  const button = el("button", "", "outreach-channel " + (isEmail ? "channel-email" : "channel-dm"));
  button.type = "button";
  button.disabled = !selectedCampaign;
  button.title = name;
  button.setAttribute("aria-label", name + " for " + creator.name);
  const mark = el("span", logo === "tiktok" ? "♪" : "", "outreach-logo " + logo);
  mark.setAttribute("aria-hidden", "true");
  button.append(mark);
  button.addEventListener("click", () => openDraft(creator, matches, channel));
  return button;
}

function prettyDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.valueOf()) ? "" : date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

function isEnglishAudio(match) {
  return /^en(?:-|$)/i.test(match.audioLanguage || "");
}

const audioLanguageNames = new Intl.DisplayNames(["en"], { type: "language" });

function audioLabel(match) {
  if (isEnglishAudio(match)) return "English audio";
  if (match.audioLanguage) {
    try {
      return "Audio: " + audioLanguageNames.of(match.audioLanguage);
    } catch {
      // Some archived videos have no usable language tag.
    }
  }
  return "Audio language unknown";
}

function matchingContent(creator, matches) {
  const posts = el("div", "", "posts");
  const commonTopics = matches[0]?.topics.filter(topic => matches.every(match => match.topics.includes(topic))) || [];
  const topics = new Set(commonTopics);
  if (creator.profileTopic && !matches.some(match => match.topics.includes(creator.profileTopic))) {
    topics.add(creator.profileTopic);
  }
  if (topics.size) {
    const labels = el("div", "", "match-topics");
    for (const topic of topics) labels.append(el("span", topic, "match-topic"));
    posts.append(labels);
  } else if (!matches.length && creator.emailLookup) {
    posts.append(el("p", "Imported profile", "muted"));
  } else if (!matches.length && outreachView === "contacted") {
    posts.append(el("p", "Matching content unavailable", "muted"));
  }

  for (const match of matches) {
    const post = el("div", "", "post");
    const title = displayPostTitle(match.title).trim();
    const genericLabel = genericPostLabel(title, match.topics);
    const link = external(genericLabel || title, match.url);
    if (genericLabel) link.setAttribute("aria-label", genericLabel + " for " + match.topics.join(", "));
    const arrow = el("span", "↗", "post-link-arrow");
    arrow.setAttribute("aria-hidden", "true");
    link.append(arrow);
    post.append(link);

    const note = match.topics.filter(topic => !topics.has(topic));
    if (creator.platform === "YouTube") note.push(audioLabel(match));
    if (match.savedAt) note.push("Saved " + prettyDate(match.savedAt));
    if (match.manual) note.push("Added manually");
    if (note.length) post.append(el("p", note.join(" · "), "muted"));
    posts.append(post);
  }
  return posts;
}

function resultRow(creator, matches) {
  const id = accountKey(creator);
  const ignored = ignoredByCreator.has(id);
  const row = el("article", "", "result-row");
  const identity = el("div", "", "creator");
  const avatar = el("span", creator.name.split(/\s+/).slice(0, 2).map(word => word[0]).join("").toUpperCase(), "avatar");
  avatar.setAttribute("aria-hidden", "true");
  const profile = el("div");
  profile.append(creator.profile ? external(creator.name, creator.profile) : el("strong", creator.name),
    el("p", [creator.platform, creator.handle].filter(Boolean).join(" · "), "muted"));
  if (creator.outreachHistory) profile.append(el("p", creator.outreachHistory.join(" · "), "muted"));
  if (Number.isSafeInteger(creator.audienceCount)) {
    const unit = creator.platform === "YouTube" ? "subscribers" : "followers";
    profile.append(el("p", creator.audienceCount.toLocaleString() + " " + unit, "muted"));
  }
  const status = statusesFor().get(contactKey(creator));
  const earlier = earlierStatuses.get(contactKey(creator, earlierStatuses));
  const joined = joinedCreators.some(record => record.campaignId === selectedCampaign &&
    matchingCreatorKey(creator, key => key === record.creatorId) === record.creatorId);
  if (status?.email || status?.dm || earlier?.email || earlier?.dm || joined) {
    const labels = el("div", "", "outreach-labels");
    if (status?.email) labels.append(el("span", "Emailed", "outreach-label"));
    if (status?.dm) labels.append(el("span", "Messaged", "outreach-label"));
    if (earlier?.email) labels.append(el("span", "Previously emailed", "outreach-label"));
    if (earlier?.dm) labels.append(el("span", "Previously messaged", "outreach-label"));
    if (joined) labels.append(el("span", "Joined", "outreach-label"));
    profile.append(labels);
  }
  identity.append(avatar, profile);
  const contact = el("div", "", "contact");
  if (creator.email) {
    contact.append(el("p", creator.email));
    if (creator.emailSource === "Added manually") {
      contact.append(el("p", creator.emailSource, "muted"));
    } else {
      const source = secureUrl(creator.emailSourceUrl, hosts[creator.platform]) || creator.profile;
      const sourceLink = external(creator.emailSource || "Email source", source);
      sourceLink.className = "muted";
      contact.append(sourceLink);
    }
  } else if (creator.profile) {
    const emailNote = creator.emailLookup === "manual" ? "No business email saved"
      : creator.emailLookup === "unavailable" ? "Public email lookup unavailable" : "No public email found";
    contact.append(el("p", emailNote, "muted"));
    if (creator.contactCheck) {
      const about = external("Check channel About", creator.contactCheck);
      about.className = "muted";
      contact.append(about);
    } else if (creator.emailLookup) {
      const profileLink = external("Check profile contact options", creator.profile);
      profileLink.className = "muted";
      contact.append(profileLink);
    }
  }
  const emailButton = el("button", creator.email ? "Edit email" : "Add email", "edit-email");
  emailButton.type = "button";
  emailButton.dataset.creator = id;
  emailButton.setAttribute("aria-label", emailButton.textContent + " for " + creator.name);
  emailButton.addEventListener("click", () => openCreatorEmail(creator));
  contact.append(emailButton);
  const posts = matchingContent(creator, matches);
  const outreach = el("div", "", "outreach");
  const actions = el("select", "", "row-actions");
  actions.setAttribute("aria-label", "Actions for " + creator.name);
  actions.dataset.creator = id;
  actions.add(new Option("Actions", ""));
  const commands = new Map();
  const addAction = (value, label, run) => {
    actions.add(new Option(label, value));
    commands.set(value, run);
  };
  const reviewingOffTopic = !outreachView && outreachFilter.value === "off-topic";
  if (selectedCampaign && !outreachView && (!ignored || reviewingOffTopic)) {
    const choices = matches.flatMap(match => match.topics
      .filter(topic => !topicFilter.value || topic.toLowerCase() === topicFilter.value)
      .map(topic => ({ match, topic })));
    for (const [index, { match, topic }] of choices.entries()) {
      const action = reviewingOffTopic ? "Restore match" : "Mark off-topic";
      const label = choices.length === 1 ? action : `${action} · ${topic} · ${displayPostTitle(match.title).slice(0, 40)}`;
      addAction("off-topic-" + index, label, () => updateOffTopic(creator, match, topic, !reviewingOffTopic, actions));
    }
  }
  if (!ignored && !reviewingOffTopic) {
    if (creator.email) outreach.append(outreachButton(creator, matches, "email"));
    if ((matches.length || creator.profile) && (creator.platform === "TikTok" || creator.platform === "Instagram")) {
      outreach.append(outreachButton(creator, matches, "dm"));
    }
    if (selectedCampaign) {
      addAction("contacted", status?.email || status?.dm ? "Edit outreach status" : "Mark contacted", () => openMark(creator));
    }
  }
  if (!reviewingOffTopic && selectedCampaign && creator.profile && !joined && (!ignored || creator.outreachHistory)) {
    const enrollment = { creator, campaignId: selectedCampaign, creatorId: id };
    if (outreachView === "contacted") {
      const button = el("button", "Mark joined", "row-action direct-join");
      button.type = "button";
      button.setAttribute("aria-label", "Mark " + creator.name + " as joined");
      button.addEventListener("click", () => updateJoined(enrollment, true, button));
      outreach.append(button);
    } else {
      addAction("joined", "Mark joined", () => updateJoined(enrollment, true, actions));
    }
  }
  if (!reviewingOffTopic && !ignored && (creator.matches.length || creator.emailLookup)) {
    const later = Boolean(outreachCreators.get(id)?.later);
    addAction("later", later ? "Remove from Contact later" : "Contact later", () => updateContactLater(creator, !later, actions));
  }
  if (!reviewingOffTopic) addAction("ignore", ignored ? "Restore" : "Ignore", () => updateIgnored(creator, !ignored, actions));
  const imported = !outreachView && importedProfiles.find(profile => accountKey(profile) === id);
  if (!reviewingOffTopic && imported && campaigns.size > 1) {
    addAction("move", "Move to campaign", () => openMoveProfile(imported, creator.name));
  }
  actions.addEventListener("change", () => {
    const run = commands.get(actions.value);
    actions.value = "";
    run?.();
  });
  outreach.append(actions);
  row.append(identity, contact, posts, outreach);
  return row;
}

const arknightsTopic = /^arknights(?:[\s:_-]*endfield)?$/i;

function endfieldTopics(match) {
  if (selectedCampaign !== "status-ai") return match.topics;
  if (!match.topics.some(topic => arknightsTopic.test(topic))) return match.topics;
  const title = displayPostTitle(match.title);
  const isEndfield = /\bendfield\b|\barknights?[\s:_-]*endfield/i.test(title);
  const otherTopics = match.topics.filter(topic => !arknightsTopic.test(topic));
  return isEndfield ? [...otherTopics, "Arknights: Endfield"] : otherTopics;
}

function matchingPosts(creator, topic) {
  const filterAudio = englishAudioFilter.checked && creator.platform === "YouTube";
  const hideOffTopic = !outreachView && !["ignored", "off-topic"].includes(outreachFilter.value);
  const requestedTopic = hideOffTopic && selectedCampaign === "status-ai" && arknightsTopic.test(topic)
    ? "arknights: endfield" : topic;
  return creator.matches.flatMap(match => {
    if (filterAudio && !isEnglishAudio(match)) return [];
    const tags = hideOffTopic ? endfieldTopics(match).filter(tag => !isOffTopic(creator, match, tag)) : match.topics;
    return tags.length && (!requestedTopic || tags.some(tag => tag.toLowerCase() === requestedTopic)) ? [{ ...match, topics: tags }] : [];
  });
}

function postKey(creator, match) {
  const tiktokId = creator.platform === "TikTok" && match.url.match(/\/(video|photo)\/(\d+)(?:[/?#]|$)/)?.[2];
  if (tiktokId) return "TikTok:" + tiktokId;
  return rosterPostKey(match.url) || creator.platform + ":" + match.url.split(/[?#]/)[0].replace(/\/$/, "");
}

function isOffTopic(creator, match, topic) {
  const key = postKey(creator, match);
  return offTopicMatches.some(record => record.campaignId === selectedCampaign && record.postKey === key &&
    record.topic === topic.toLowerCase());
}

function passesDiscoveryFilters(creator, id, showingIgnored = false) {
  return ignoredByCreator.has(id) === showingIgnored &&
    (outreachFilter.value !== "uncontacted" || !hasAnyOutreach(matchingCreatorKey(creator, hasAnyOutreach)));
}

function matchesYoutubeBatch(creator, topic, id) {
  return creator.platform === "YouTube" && passesDiscoveryFilters(creator, id) &&
    (!$("#email-filter").checked || emailByCreator.get(id) || creator.email) &&
    matchingPosts(creator, topic.toLowerCase()).length;
}

function matchesCreatorName(creator, query) {
  const handleQuery = query.replace(/^@/, "");
  return creator.name.toLowerCase().includes(query) ||
    Boolean(handleQuery && creator.handle?.toLowerCase().includes(handleQuery));
}

function creatorLookupQuery() {
  return outreachView === "contacted" ? creatorLookup.value.trim().toLowerCase() : "";
}

function contactedLookup(creators) {
  const known = new Map();
  const snapshots = [...outreachCreators.values()].map(record => record.creator).filter(Boolean);
  for (const creator of [...creators, ...snapshots]) {
    for (const key of [accountKey(creator), rosterProfileKey(creator.profile), ...importProfileKeys(creator)]) {
      if (key && !known.has(key)) known.set(key, creator);
    }
  }
  const contacted = new Map();
  for (const [campaignId, statuses] of [["", earlierStatuses], ...campaignStatuses]) {
    const label = campaigns.get(campaignId)?.name || campaignId || "Earlier outreach";
    for (const id of statuses.keys()) {
      if (!wasContacted(id, statuses)) continue;
      const snapshot = outreachCreators.get(id)?.creator || legacyContact(id);
      const creator = known.get(id) || known.get(rosterProfileKey(snapshot.profile)) || snapshot;
      const key = rosterProfileKey(creator.profile) || accountKey(creator);
      if (!contacted.has(key)) contacted.set(key, { ...creator, outreachHistory: [] });
      const history = contacted.get(key).outreachHistory;
      if (!history.includes(label)) history.push(label);
    }
  }
  return [...contacted.values()];
}

function renderJoined() {
  const query = $("#joined-search").value.trim().toLowerCase();
  const matchingCreators = joinedCreators.filter(({ creator }) => matchesCreatorName(creator, query));
  const rows = matchingCreators.map(record => {
    const { creator, campaignId, joinedAt } = record;
    const campaign = campaigns.get(campaignId)?.name || campaignId;
    const row = el("tr");
    const identity = el("td");
    identity.append(external(creator.name, creator.profile),
      el("p", [creator.platform, creator.handle].filter(Boolean).join(" · "), "muted"));
    const action = el("td");
    const button = el("button", "Remove mark");
    button.type = "button";
    button.setAttribute("aria-label", "Remove joined mark for " + creator.name + " in " + campaign);
    button.addEventListener("click", () => updateJoined(record, false, button));
    action.append(button);
    row.append(identity, el("td", campaign), el("td", prettyDate(joinedAt)), action);
    return row;
  });
  $("#joined-rows").replaceChildren(...rows);
  $("#joined-table-shell").hidden = rows.length === 0;
  const empty = $("#joined-empty");
  empty.hidden = rows.length > 0;
  empty.textContent = joinedCreators.length ? "No joined creators match your search." : "No creators marked as joined yet.";
  $("#result-status").textContent = `${rows.length} ${rows.length === 1 ? "campaign enrollment" : "campaign enrollments"}`;
}

function deferRenderWhileSelecting() {
  if (supportsOpenSelect && $(`:is(${refreshedSelects}):open`)) {
    // Replacing a select or its options closes the browser's native picker.
    deferredRender ??= setTimeout(() => {
      deferredRender = null;
      render();
    }, 150);
    return true;
  }
  if (!supportsOpenSelect && document.activeElement?.matches(refreshedSelects)) {
    renderOnSelectExit = true;
    return true;
  }
  return false;
}

function render() {
  if (deferRenderWhileSelecting()) return;
  clearTimeout(deferredRender);
  deferredRender = null;
  renderOnSelectExit = false;
  const showingJoined = outreachView === "joined";
  const showingContacted = outreachView === "contacted";
  const showingResults = !outreachView && !showSaved;
  $("#joined-panel").hidden = !showingJoined;
  $("#discovery-panel").hidden = showingJoined;
  $("#discovery-actions").hidden = !showingResults;
  $("#discovery-search").hidden = !showingResults;
  const issues = $("#search-issues");
  issues.hidden = !showingResults || !issues.querySelector("li");
  const titles = { contacted: "Contacted", joined: "Joined creators", later: "Contact later", "earlier-results": "Earlier results" };
  $("#results-title").textContent = titles[outreachView] || (showSaved ? "Saved results" : "Creator results");
  $("#workspace-context").textContent = showingContacted && selectedCampaign ? "Mark joined in " + campaigns.get(selectedCampaign).name
    : showingJoined ? "All campaigns" : outreachView === "later" ? "Outreach" : showingResults ? "Discovery" : "Search history";
  const contactedCount = [...statusesFor().values()].filter(status => status.email || status.dm).length;
  $("#sidebar-contacted-count").textContent = contactedCount || "";
  $("#sidebar-joined-count").textContent = joinedCreators.length || "";
  const statusSlot = $(showingJoined ? "#joined-result-status-slot" : "#result-status-slot");
  const summary = $("#result-status");
  if (summary.parentElement !== statusSlot) statusSlot.append(summary);
  const activeFilters = Number($("#email-filter").checked) + Number(englishAudioFilter.checked)
    + Number(!outreachView && Boolean(outreachFilter.value));
  filterToggle.textContent = activeFilters ? `Filters (${activeFilters})` : "Filters";
  if (showingJoined) {
    renderJoined();
    return;
  }
  const lookupQuery = creatorLookupQuery();
  $("#creator-lookup-field").hidden = outreachView !== "contacted";
  $("#discovery-filters").hidden = Boolean(lookupQuery);
  const showingIgnored = !outreachView && outreachFilter.value === "ignored";
  const showingOffTopic = !outreachView && outreachFilter.value === "off-topic";
  const earlierResultsView = outreachView === "earlier-results";
  const discoveryView = !outreachView && !showingIgnored && !showingOffTopic;
  const checkCampaignRoster = sheetDedupe.checked && discoveryView;
  let rosterExcluded = 0;
  let outreachExcluded = 0;
  let rosterChecking = false;
  const archived = outreachView || showingIgnored ? [...results, ...saved] : showSaved ? saved : results;
  let creators = mergeCreators(earlierResultsView ? earlierResults : [...archived, ...manual, ...importedProfiles]);
  const earlierView = outreachView === "contacted" && contactedScope.value === "earlier";
  $("#contacted-scope-field").hidden = outreachView !== "contacted" || Boolean(lookupQuery);
  if (showingOffTopic) {
    creators = mergeCreators(offTopicMatches.filter(record => record.campaignId === selectedCampaign).map(record => record.creator));
  } else if (lookupQuery) {
    creators = contactedLookup(creators);
  } else if (outreachView && !earlierResultsView) {
    const statuses = earlierView ? earlierStatuses : statusesFor();
    const ids = outreachView === "contacted" ? [...statuses.keys()].filter(id => wasContacted(id, statuses))
      : [...outreachCreators.keys()].filter(id => outreachCreators.get(id).later);
    const current = new Map(creators.map(creator => [
      outreachView === "contacted" ? contactKey(creator, statuses) : accountKey(creator), creator,
    ]));
    creators = ids.map(id => {
      const snapshot = outreachCreators.get(id)?.creator;
      const live = current.get(id);
      if (live && snapshot) return mergeCreators([live, snapshot])[0];
      return live || structuredClone(snapshot) || legacyContact(id);
    });
  } else if (showingIgnored) {
    const visibleIds = new Set(creators.map(accountKey));
    for (const [id, name] of ignoredByCreator) {
      if (!visibleIds.has(id)) {
        const separator = id.indexOf(":");
        creators.push({ id, platform: id.slice(0, separator), name: name || id.slice(separator + 1), matches: [] });
      }
    }
  }
  if (!lookupQuery) {
    const topics = new Map();
    for (const creator of creators) {
      const originalArknights = discoveryView && selectedCampaign === "status-ai" && /^arknights$/i.test(creator.profileTopic);
      if (creator.profileTopic && !originalArknights) topics.set(creator.profileTopic.toLowerCase(), creator.profileTopic);
      for (const match of creator.matches) {
        const matchTopics = discoveryView ? endfieldTopics(match) : match.topics;
        for (const topic of matchTopics) topics.set(topic.toLowerCase(), topic);
      }
    }
    const selection = topicFilter.value;
    topicFilter.replaceChildren(new Option("All topics", ""), ...[...topics].map(([key, label]) => new Option(label, key)));
    if (topics.has(selection)) topicFilter.value = selection;
  }
  const filtered = [];
  for (const creator of creators) {
    const id = accountKey(creator);
    const email = emailByCreator.get(id);
    let matches = creator.matches;
    if (showingOffTopic) {
      matches = matches.filter(match => !topicFilter.value || match.topics.some(topic => topic.toLowerCase() === topicFilter.value));
      if (!matches.length) continue;
    } else if (lookupQuery) {
      if (!matchesCreatorName(creator, lookupQuery)) continue;
    } else {
      if (discoveryView && !showSaved && creator.platform === "YouTube" &&
          (youtubeOverflow.has(id) || (youtubeBatchKnown && !youtubeBatchKnown.has(id)))) continue;
      if ((platform && creator.platform !== platform) || ($("#email-filter").checked && !(email || creator.email))) continue;
      if (!outreachView && !passesDiscoveryFilters(creator, id, showingIgnored)) {
        outreachExcluded++;
        continue;
      }
      const filterAudio = englishAudioFilter.checked && creator.platform === "YouTube";
      matches = matchingPosts(creator, topicFilter.value);
      if (!matches.length && discoveryView && selectedCampaign === "status-ai" && /^arknights$/i.test(creator.profileTopic)) continue;
      const profileOnly = creator.profileTopic?.toLowerCase() === topicFilter.value ||
        ((creator.emailLookup || showingIgnored || outreachView) && !topicFilter.value && !creator.matches.length);
      if (!matches.length && (filterAudio || !profileOnly)) continue;
      if (checkCampaignRoster && !campaignRoster) continue;
      if (checkCampaignRoster && listedOnCampaignRoster(creator)) {
        rosterExcluded++;
        continue;
      }
      if (checkCampaignRoster && checkRosterEmail(rosterEmail(creator)) instanceof Promise) {
        rosterChecking = true;
        continue;
      }
    }
    if (email) {
      creator.email = email;
      creator.emailSource = "Added manually";
      creator.emailSourceUrl = "";
    }
    filtered.push({ creator, matches });
  }
  $("#sheet-dedupe-field").hidden = !discoveryView;
  $("#campaign-roster").hidden = !checkCampaignRoster;
  $("#refresh-campaign-roster").disabled = Boolean(campaignRosterRequest);
  $("#campaign-roster-status").textContent = campaignRosterError || (campaignRosterRequest || rosterChecking
    ? "Checking the outreach spreadsheet…"
    : `Spreadsheet checked · ${rosterExcluded} ${rosterExcluded === 1 ? "creator" : "creators"} hidden`);
  const pageCount = Math.max(1, Math.ceil(filtered.length / pageSize));
  if (findResult) {
    const index = filtered.findIndex(({ creator }) => findResult(creator));
    if (index >= 0) resultPage = Math.floor(index / pageSize) + 1;
    findResult = null;
  }
  resultPage = Math.min(resultPage, pageCount);
  const offset = (resultPage - 1) * pageSize;
  const rows = $("#rows");
  const focusedAction = document.activeElement?.matches(".row-actions") ? document.activeElement.dataset.creator : "";
  rows.replaceChildren(...filtered.slice(offset, offset + pageSize).map(({ creator, matches }) => resultRow(creator, matches)));
  if (focusedAction) {
    [...rows.querySelectorAll(".row-actions")].find(action => action.dataset.creator === focusedAction)?.focus({ preventScroll: true });
  }
  $("#result-table").hidden = !filtered.length;
  $("#result-pages").hidden = pageCount < 2;
  $("#result-page-status").textContent = `Page ${resultPage} of ${pageCount}`;
  $("#previous-page").disabled = resultPage <= 1;
  $("#next-page").disabled = resultPage >= pageCount;
  const empty = $("#empty");
  empty.hidden = filtered.length > 0;
  empty.textContent = lookupQuery ? "No contacted creators match your search."
    : showingOffTopic ? "No off-topic matches to show for this campaign."
    : checkCampaignRoster && (!campaignRoster || rosterChecking) ? "Results will appear after the outreach spreadsheet is checked."
    : discoveryView && !showSaved && search?.status === "running" && !search.append
      ? "No matching creators to display yet. Topic searches are still running."
    : earlierResultsView ? earlierResultsError || (earlierResultsRequest ? "Loading earlier results…"
      : creators.length ? "No earlier results match these filters." : "No earlier results were saved before campaign tracking.")
    : rosterExcluded ? "No unlisted creators match these filters."
    : showingIgnored && !ignoredByCreator.size ? "No ignored creators."
    : creators.length ? "No results match these filters."
    : outreachView === "contacted" ? (earlierView ? "No earlier outreach records." : "No creators marked as contacted for this campaign.")
    : outreachView === "later" ? "No creators saved for later."
    : showSaved ? "No saved results yet."
    : search?.status === "running" ? "Waiting for results."
    : search ? "No creator results are available for this search."
    : "Search for a topic, import profile links, or add a post to get started.";
  const status = $("#result-status");
  const creatorCount = `${filtered.length} ${filtered.length === 1 ? "creator" : "creators"}`;
  const filterCounts = discoveryView && creators.length
    ? [`${creators.length} loaded before filters`,
      outreachExcluded ? `${outreachExcluded} hidden by outreach status` : ""].filter(Boolean).join(" · ")
    : "";
  if (outreachView || lookupQuery) status.textContent = creatorCount;
  else if (!search && !creators.length && !showSaved) status.textContent = "";
  else if (!showSaved && search?.status === "running") {
    const finished = search.tasks.filter(task => !["queued", "running"].includes(task.status)).length;
    const previous = results.length && displayedSearchId !== search.id ? " · Showing previous results" : "";
    status.textContent = `${creatorCount} · ${finished} of ${search.tasks.length} platform searches finished${previous}`;
  } else {
    status.textContent = `${creatorCount}${showingOffTopic ? " · Off-topic" : showingIgnored ? " · Ignored" : showSaved ? " · Saved results" : ""}`;
  }
  if (filterCounts) status.textContent += " · " + filterCounts;
  renderMore();
}

function firstResultPage() {
  resultPage = 1;
  render();
}

function setOutreachView(view) {
  outreachView = view;
  outreachViewButtons.forEach(button => button.setAttribute("aria-pressed",
    String(button.dataset.outreachView === view && (view || !showSaved))));
  $("#outreach-filter-label").hidden = Boolean(view);
  archiveButton.setAttribute("aria-pressed", String(!view && showSaved));
  topicFilter.value = "";
  $("#row-status").hidden = true;
}

function focusCurrentView() {
  const active = sidebar.querySelector('[aria-pressed="true"]');
  (sidebar.hidden ? sidebarToggle : active || sidebarToggle).focus();
}

function scopedPath(path, campaignId = selectedCampaign) {
  return path + "?" + new URLSearchParams({ campaignId });
}

function loadEarlierResults() {
  if (!earlierResultsRequest) {
    earlierResultsError = "";
    earlierResultsRequest = Promise.all([api("/api/search-state"), api("/api/imported-profiles")])
      .then(([{ latest }, { profiles }]) => {
        earlierResults = [...(latest?.creators || []), ...readStore("saved", []), ...readStore("manual", []), ...profiles];
      }).catch(error => { earlierResultsError = error.message; }).finally(() => {
        earlierResultsRequest = undefined;
        render();
      });
  }
}

function moveResultPage(delta) {
  resultPage = Math.max(1, resultPage + delta);
  render();
  $("#results-title").scrollIntoView({ block: "start" });
}

function renderMore() {
  if (deferRenderWhileSelecting()) return;
  const topics = pagingSearch?.topics || [];
  $("#provider-more").hidden = !topics.length || showSaved || Boolean(outreachView) ||
    ["ignored", "off-topic"].includes(outreachFilter.value);
  const current = moreTopic.value;
  moreTopic.replaceChildren(...topics.map(topic => new Option(topic, topic)));
  moreTopic.value = topics.find(topic => topic.toLowerCase() === topicFilter.value) || (topics.includes(current) ? current : topics[0] || "");
  $("#more-topic-label").hidden = topics.length < 2;
  renderMoreOptions();
}

function renderMoreOptions() {
  const { value: topic } = moreTopic;
  for (const [name, button] of Object.entries(moreButtons)) {
    const cursors = name === "YouTube" ? pagingSearch?.youtubePages : pagingSearch?.instagramLimits;
    const buffered = name === "YouTube" && results.some(creator => {
      const id = accountKey(creator);
      return youtubeOverflow.has(id) && matchesYoutubeBatch(creator, topic, id) && !listedOnCampaignRoster(creator);
    });
    const exhausted = cursors?.[topic] === null && !buffered;
    button.disabled = !topic || searchButton.disabled || exhausted;
    button.textContent = exhausted ? name + " · no more results" : "Load more from " + name;
  }
  if (topic) tiktokMore.href = tiktokSearchUrl(topic);
  else tiktokMore.removeAttribute("href");
}

function showIssues(job, error) {
  const box = $("#search-issues");
  const list = el("ul");
  const grouped = new Map();
  for (const task of job?.tasks || []) {
    if (!task.message) continue;
    const key = task.platform + " · " + task.message;
    grouped.set(key, [...(grouped.get(key) || []), task.topic]);
  }
  if (error) list.append(el("li", error, "error"));
  if (job?.storageError) list.append(el("li", job.storageError, "error"));
  if (job?.status === "interrupted") list.append(el("li", "The previous search stopped early. Showing results saved before it stopped."));
  for (const [issue, topics] of grouped) list.append(el("li", issue + " (" + topics.join(", ") + ")"));
  box.replaceChildren(list);
  box.hidden = !list.children.length || Boolean(outreachView) || showSaved;
}

async function api(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok && !(response.status === 409 && data.id)) throw new Error(data.error || "Request failed.");
  return data;
}

function refreshOutreach() {
  if (!statusRequest) {
    const pendingMark = Promise.resolve(markRequest).catch(() => {});
    statusRequest = pendingMark.then(() => api("/api/outreach")).then(({ statuses, campaignStatuses: scoped, ignored, emails, creators, joined, offTopic }) => {
      earlierStatuses.clear();
      for (const [id, status] of Object.entries(statuses)) earlierStatuses.set(id, status);
      campaignStatuses = new Map(Object.entries(scoped).map(([id, records]) => [id, new Map(Object.entries(records))]));
      ignoredByCreator = new Map(Object.entries(ignored || {}));
      emailByCreator = new Map(Object.entries(emails || {}));
      outreachCreators = new Map(Object.entries(creators || {}));
      joinedCreators = joined || [];
      offTopicMatches = offTopic || [];
      $("#outreach-error").hidden = true;
      outreachFilter.disabled = false;
      render();
    }).catch(error => {
      const notice = $("#outreach-error");
      notice.textContent = error.message;
      notice.hidden = false;
      outreachFilter.value = "";
      outreachFilter.disabled = true;
      render();
      throw error;
    }).finally(() => { statusRequest = undefined; });
  }
  return statusRequest;
}

function openCreatorEmail(creator) {
  emailContext = accountKey(creator);
  $("#creator-email-title").textContent = creator.email ? "Edit email" : "Add email";
  $("#creator-email-name").textContent = creator.name + " · " + creator.platform;
  emailInput.value = creator.email || "";
  emailError.hidden = true;
  emailDialog.showModal();
}

async function updateJoined({ creator, creatorId, campaignId }, joined, button) {
  const notice = $("#row-status");
  const campaign = campaigns.get(campaignId)?.name || campaignId;
  const focused = document.activeElement === button;
  button.disabled = true;
  notice.hidden = true;
  try {
    if (statusRequest) await statusRequest.catch(() => {});
    const { record } = await api("/api/outreach/joined", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ creatorId, campaignId, joined, creator: joined
        ? { name: creator.name, platform: creator.platform, profile: creator.profile, handle: creator.handle }
        : undefined }),
    });
    joinedCreators = joinedCreators.filter(item => item.creatorId !== creatorId || item.campaignId !== campaignId);
    if (record) joinedCreators.unshift(record);
    render();
    if (focused && document.activeElement === document.body) {
      if (outreachView === "contacted") creatorLookup.focus();
      else focusCurrentView();
    }
    notice.textContent = joined ? `${creator.name} marked as joined for ${campaign}.`
      : `Joined mark removed for ${creator.name} in ${campaign}.`;
  } catch (error) {
    notice.textContent = error.message;
  } finally {
    button.disabled = false;
    notice.hidden = false;
  }
}

emailForm.addEventListener("submit", async event => {
  event.preventDefault();
  const creatorId = emailContext;
  const email = emailInput.value.trim();
  const save = emailForm.querySelector("button[type=submit]");
  const close = emailDialog.querySelector("[data-close]");
  close.disabled = save.disabled = emailInput.disabled = true;
  emailError.hidden = true;
  try {
    if (statusRequest) await statusRequest.catch(() => {});
    const savedEmail = await api("/api/outreach/email", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ creatorId, email }),
    });
    emailByCreator.set(creatorId, savedEmail.email);
    render();
    emailDialog.close();
  } catch (error) {
    emailError.textContent = error.message;
    emailError.hidden = false;
  } finally {
    close.disabled = save.disabled = emailInput.disabled = false;
  }
});
emailDialog.addEventListener("cancel", event => {
  if (emailInput.disabled) event.preventDefault();
});
emailDialog.addEventListener("close", () => {
  const button = $$(".edit-email").find(item => item.dataset.creator === emailContext);
  (button || topicFilter).focus();
  emailContext = undefined;
});

async function updateOffTopic(creator, match, topic, marked, actions) {
  const notice = $("#row-status");
  const campaignId = selectedCampaign;
  const key = postKey(creator, match);
  const creatorId = accountKey(creator);
  const focused = document.activeElement === actions;
  actions.disabled = true;
  notice.hidden = true;
  try {
    if (statusRequest) await statusRequest;
    const { id, name, handle, profile, platform } = creator;
    const record = await api("/api/outreach/off-topic", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ campaignId, creatorId, postKey: key, marked,
        creator: { id, name, handle, profile, platform, matches: [{ ...match, topics: [topic] }] } }),
    });
    offTopicMatches = offTopicMatches.filter(item => item.campaignId !== record.campaignId ||
      item.postKey !== record.postKey || item.topic !== record.topic);
    if (marked) offTopicMatches.unshift(record);
    if (focused && (document.activeElement === actions || document.activeElement === document.body)) filterToggle.focus();
    render();
    notice.textContent = marked ? `Match marked off-topic for ${topic}.` : `Match restored for ${topic}.`;
  } catch (error) {
    notice.textContent = error.message;
  } finally {
    actions.disabled = false;
    notice.hidden = false;
  }
}

async function updateIgnored(creator, ignored, button) {
  const id = accountKey(creator);
  const notice = $("#row-status");
  const focused = document.activeElement === button;
  button.disabled = true;
  notice.hidden = true;
  try {
    if (statusRequest) await statusRequest;
    await api("/api/outreach/ignore", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ creatorId: id, ignored, name: creator.name }),
    });
    if (ignored) ignoredByCreator.set(id, creator.name);
    else ignoredByCreator.delete(id);
    render();
    if (focused) {
      if (outreachView) focusCurrentView();
      else filterToggle.focus();
    }
    notice.textContent = ignored ? `${creator.name} ignored. Use Results → Filters → Ignored to restore.` : `${creator.name} restored.`;
  } catch (error) {
    notice.textContent = error.message;
  } finally {
    button.disabled = false;
    notice.hidden = false;
  }
}

async function updateContactLater(creator, later, button) {
  const id = accountKey(creator);
  const notice = $("#row-status");
  const focused = document.activeElement === button;
  button.disabled = true;
  notice.hidden = true;
  try {
    if (statusRequest) await statusRequest;
    const saved = await api("/api/outreach/later", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ creatorId: id, later, creator: later ? creator : undefined }),
    });
    if (saved.later) outreachCreators.set(id, { creator: saved.creator, later: true });
    else if (hasAnyOutreach(id)) outreachCreators.set(id, { ...outreachCreators.get(id), later: false });
    else outreachCreators.delete(id);
    render();
    if (focused && document.activeElement === document.body) {
      focusCurrentView();
    }
    notice.textContent = later ? `${creator.name} saved to Contact later.` : `${creator.name} removed from Contact later.`;
  } catch (error) {
    notice.textContent = error.message;
  } finally {
    button.disabled = false;
    notice.hidden = false;
  }
}

function showMarkStatus({ creator, campaignId }) {
  const statuses = statusesFor(campaignId);
  const status = statuses.get(contactKey(creator, statuses)) || {};
  for (const [channel, input] of Object.entries(markInputs)) {
    input.checked = Boolean(status[channel]);
    $("#mark-" + channel + "-date").textContent = status[channel] ? "· " + prettyDate(status[channel]) : "";
  }
}

async function openMark(creator, campaignId = selectedCampaign) {
  const context = { creator, campaignId };
  markContext = context;
  $("#mark-creator").textContent = [creator.name, creator.platform, campaigns.get(campaignId).name].join(" · ");
  $("#mark-dm-option").hidden = creator.platform === "YouTube";
  $("#mark-fields").disabled = true;
  $("#mark-status").textContent = "Loading outreach status…";
  showMarkStatus(context);
  markDialog.showModal();
  try {
    await refreshOutreach();
    if (markContext !== context) return;
    showMarkStatus(context);
    $("#mark-status").textContent = "";
    $("#mark-fields").disabled = false;
  } catch (error) {
    if (markContext === context) $("#mark-status").textContent = error.message;
  }
}

async function updateMark(channel) {
  const context = markContext;
  const { creator, campaignId } = context;
  const marked = markInputs[channel].checked;
  const close = markDialog.querySelector("[data-close]");
  close.disabled = true;
  $("#mark-fields").disabled = true;
  $("#mark-status").textContent = "Saving…";
  try {
    if (statusRequest) await statusRequest.catch(() => {});
    const id = contactKey(creator, statusesFor(campaignId));
    markRequest = api("/api/outreach", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ creatorId: id, campaignId, channel, marked, creator: marked ? creator : undefined }),
    });
    const { status, creator: snapshot } = await markRequest;
    if (!campaignStatuses.has(campaignId)) campaignStatuses.set(campaignId, new Map());
    campaignStatuses.get(campaignId).set(id, status);
    if (snapshot) outreachCreators.set(id, { ...outreachCreators.get(id), creator: snapshot });
    else if (!hasAnyOutreach(id) && !outreachCreators.get(id)?.later) outreachCreators.delete(id);
    if (markContext === context) $("#mark-status").textContent = "Saved.";
    render();
  } catch (error) {
    if (markContext === context) $("#mark-status").textContent = error.message;
  } finally {
    markRequest = undefined;
    close.disabled = false;
    if (markContext === context) {
      showMarkStatus(context);
      $("#mark-fields").disabled = false;
    }
  }
}

function setSearchBusy(busy) {
  searchBusy = busy;
  searchButton.disabled = busy || !selectedCampaign;
  activeCampaignInput.disabled = searchButton.disabled;
  searchButton.textContent = busy ? "Searching…" : "Search topics";
  renderMore();
}

function restoreQuery(topics) {
  queryInput.value = topics.join(", ");
  renderTikTokSearches(queryInput.value);
}

function readySearchCreators(job) {
  if (job.status !== "running") return job.creators;
  if (job.append) return sheetDedupe.checked ? [] : job.creators;
  const finishedTopics = new Map();
  for (const task of job.tasks) {
    if (task.status === "queued" || task.status === "running") continue;
    if (!finishedTopics.has(task.platform)) finishedTopics.set(task.platform, new Set());
    finishedTopics.get(task.platform).add(task.topic.toLowerCase());
  }
  return job.creators.flatMap(creator => {
    const topics = finishedTopics.get(creator.platform);
    if (!topics) return [];
    const matches = creator.matches.flatMap(match => {
      const tags = match.topics.filter(topic => topics.has(topic.toLowerCase()));
      return tags.length ? [{ ...match, topics: tags }] : [];
    });
    return matches.length ? [{ ...creator, matches }] : [];
  });
}

async function pollSearch(id, restoreTopics = false) {
  await refreshOutreach().catch(() => {});
  for (;;) {
    search = await api(scopedPath("/api/search/" + id));
    if (restoreTopics) {
      restoreQuery(search.topics);
      restoreTopics = false;
    }
    const ready = readySearchCreators(search);
    const usable = ready.length || (search.status === "done" && search.tasks.every(task => task.status === "done"));
    if (usable) {
      if (!search.append && displayedSearchId !== search.id) youtubeOverflow = new Set();
      results = ready;
      displayedSearchId = search.id;
    }
    render();
    const keptPrevious = !usable && search.status === "done" && results.length;
    showIssues(search, keptPrevious ? "This search returned no usable results. Your previous results are still shown." : "");
    if (search.status === "done") break;
    await new Promise(resolve => setTimeout(resolve, 1200));
  }
  const dated = search.creators.map(creator => ({
    ...creator, matches: creator.matches.map(match => ({ ...match, savedAt: match.savedAt || search.finishedAt })),
  }));
  if (dated.length) {
    saved = mergeCreators([...dated, ...saved]).slice(0, 200).map(creator => ({
      ...creator, matches: creator.matches.slice(0, 60),
    }));
    if (!writeStore("saved:" + selectedCampaign, saved)) showIssues(search, "The browser could not update its saved results archive.");
  }
  ({ latest: pagingSearch } = await api(scopedPath("/api/search-state")));
  await refreshOutreach().catch(() => {});
  renderMore();
}

async function searchFor(query) {
  moreStatus.textContent = "";
  resultPage = 1;
  setSearchBusy(true);
  showSaved = false;
  setOutreachView("");
  platform = "";
  $$("[data-platform]").forEach(button => button.setAttribute("aria-pressed", String(!button.dataset.platform)));
  render();
  showIssues(null);
  try {
    if (!await checkSpreadsheetBeforeResults()) return;
    const { id } = await api("/api/search", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, campaignId: selectedCampaign }),
    });
    const previousSearchId = pagingSearch?.id;
    await pollSearch(id);
    if (!search.append && pagingSearch?.id !== previousSearchId) {
      youtubeOverflow = new Set();
      saveYoutubeOverflow();
      render();
    }
  } catch (error) {
    showIssues(search, error.message);
  } finally {
    setSearchBusy(false);
  }
}

function saveYoutubeOverflow() {
  writeStore("youtubeOverflow:" + selectedCampaign, { searchId: pagingSearch?.id, ids: [...youtubeOverflow] });
}

async function nextProviderPage(provider, topic) {
  const response = await api("/api/search/more", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ platform: provider, topic, searchId: pagingSearch.id, campaignId: selectedCampaign }),
  });
  if (response.error) throw new Error(response.error);
  await pollSearch(response.id);
  return search.tasks.find(task => task.platform === provider)?.message || search.storageError || "";
}

async function youtubeCandidates(topic, existing) {
  const candidates = results.filter(creator => {
    const id = accountKey(creator);
    return (!existing.has(id) || youtubeOverflow.has(id)) && matchesYoutubeBatch(creator, topic, id);
  });
  if (sheetDedupe.checked) {
    if (campaignRosterRequest) await campaignRosterRequest;
    if (!campaignRoster) return [];
    await Promise.all(candidates.map(creator => checkRosterEmail(rosterEmail(creator))));
  }
  return candidates.filter(creator => !listedOnCampaignRoster(creator)).map(accountKey);
}

async function loadYoutubeBatch(topic, existing) {
  youtubeBatchKnown = existing;
  platform = "YouTube";
  $$("[data-platform]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset.platform === platform)));
  topicFilter.value = topic.toLowerCase();
  render();
  let eligible = [];
  let issue = "";
  let pages = 0;
  try {
    eligible = await youtubeCandidates(topic, existing);
    while (eligible.length < pageSize && pages < youtubePageBudget && pagingSearch.youtubePages?.[topic] !== null) {
      moreStatus.textContent = `Finding YouTube creators · ${eligible.length} of ${pageSize} found…`;
      issue = await nextProviderPage("YouTube", topic);
      pages++;
      eligible = await youtubeCandidates(topic, existing);
      if (issue) break;
    }
  } catch (error) {
    issue = error.message;
  } finally {
    const batch = new Set(eligible.slice(0, pageSize));
    for (const id of batch) youtubeOverflow.delete(id);
    for (const id of eligible.slice(pageSize)) youtubeOverflow.add(id);
    youtubeBatchKnown = undefined;
    if ([...topicFilter.options].some(option => option.value === topic.toLowerCase())) {
      topicFilter.value = topic.toLowerCase();
    }
    saveYoutubeOverflow();
    moreStatus.textContent = `${batch.size} of ${pageSize} new YouTube creators added.`;
    if (batch.size < pageSize) {
      const reason = issue || (pagingSearch.youtubePages?.[topic] === null ? "YouTube has no more pages for this topic."
        : "Checked three YouTube pages. Load more to keep looking.");
      moreStatus.textContent += " " + reason;
    }
    findResult = creator => batch.has(accountKey(creator));
    render();
  }
}

async function loadMore(provider) {
  if (moreButtons[provider].disabled || !moreTopic.value || !pagingSearch) return;
  const topic = moreTopic.value;
  const previousIds = new Set([...results, ...manual, ...importedProfiles].map(accountKey));
  setSearchBusy(true);
  moreStatus.textContent = `Loading more from ${provider}…`;
  try {
    if (!await checkSpreadsheetBeforeResults()) {
      moreStatus.textContent = "";
      return;
    }
    if (provider === "YouTube") {
      await loadYoutubeBatch(topic, previousIds);
      return;
    }
    await nextProviderPage(provider, topic);
    saveYoutubeOverflow();
    if (search.append && search.tasks[0]?.platform === provider && typeof search.addedCreators === "number" && !search.tasks[0]?.message) {
      if (sheetDedupe.checked) await Promise.all(results.map(creator => checkRosterEmail(rosterEmail(creator))));
      const count = results.filter(creator => {
        const id = accountKey(creator);
        return !previousIds.has(id) && !ignoredByCreator.has(id) &&
          matchingPosts(creator, topic.toLowerCase()).length && !listedOnCampaignRoster(creator);
      }).length;
      moreStatus.textContent = count ? `${count} new ${count === 1 ? "creator" : "creators"} returned.`
        : "No new creators in this batch matched the current filters.";
      findResult = creator => !previousIds.has(accountKey(creator));
      render();
    } else {
      moreStatus.textContent = "";
    }
  } catch (error) {
    moreStatus.textContent = error.message;
  } finally {
    setSearchBusy(false);
  }
}

function restoreBrowserArchive() {
  const dates = saved.flatMap(creator => creator.matches.map(match => match.savedAt)).filter(Boolean);
  const newest = dates.sort().at(-1);
  if (!newest) return;
  results = saved.map(creator => ({
    ...creator, matches: creator.matches.filter(match => match.savedAt === newest),
  })).filter(creator => creator.matches.length);
  const topics = [...new Set(results.flatMap(creator => creator.matches.flatMap(match => match.topics)))];
  const recentTopics = topics.slice(0, 5);
  if (!queryInput.value) restoreQuery(recentTopics);
  return { creators: results, topics: recentTopics, finishedAt: newest };
}

async function restoreSearch({ restoreTopics = true } = {}) {
  if (!selectedCampaign) return;
  setSearchBusy(true);
  const profilesRequest = api(scopedPath("/api/imported-profiles")).then(({ profiles }) => {
    importedProfiles = profiles;
    render();
  }).catch(error => {
    const notice = $("#profile-import-status");
    notice.textContent = error.message;
    notice.hidden = false;
  });
  try {
    let { latest, activeId } = await api(scopedPath("/api/search-state"));
    if (!latest) {
      const archive = restoreBrowserArchive();
      if (archive && !activeId) {
        ({ latest } = await api("/api/search-state/import", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...archive, campaignId: selectedCampaign }),
        }));
      }
    }
    if (latest) {
      search = latest;
      pagingSearch = latest;
      const overflow = readStore("youtubeOverflow:" + selectedCampaign, {});
      youtubeOverflow = new Set(overflow.searchId === latest.id ? overflow.ids : []);
      const ready = readySearchCreators(latest);
      if (ready.length || latest.status !== "running") {
        results = ready;
        displayedSearchId = latest.id;
      }
      if (restoreTopics && !queryInput.value) restoreQuery(latest.topics);
      showIssues(latest);
    }
    render();
    if (activeId) {
      await pollSearch(activeId, restoreTopics);
    }
  } catch (error) {
    if (!results.length) restoreBrowserArchive();
    render();
    showIssues(search, error.message);
  } finally {
    await profilesRequest;
    setSearchBusy(false);
    if (!queryInput.value && selectedCampaign) restoreQuery(campaigns.get(selectedCampaign).games);
  }
}

function personalize(template, campaign, game) {
  const { name, platform } = draft.creator;
  const values = { creator: name, content: game, game, platform, campaign: campaign.name };
  return template.replace(/\{\{(creator|content|game|platform|campaign)\}\}/g, (_, key) => values[key]);
}

function appendFormatted(parent, line) {
  const tokens = line.split(/(\*\*[^*]+\*\*|https?:\/\/[^\s]+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,})/g);
  for (const token of tokens) {
    if (token.startsWith("**") && token.endsWith("**") && token.length > 4) parent.append(el("strong", token.slice(2, -2)));
    else if (token.startsWith("https://") || token.startsWith("http://")) parent.append(external(token, token));
    else if (/^[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}$/.test(token)) parent.append(external(token, "mailto:" + token));
    else parent.append(document.createTextNode(token));
  }
}

function renderEmail(body) {
  for (const block of body.split(/\n[\t ]*\n/)) {
    let list;
    let paragraph;
    for (const line of block.split("\n")) {
      if (line.startsWith("- ")) {
        paragraph = undefined;
        if (!list) {
          list = el("ul");
          draftBody.append(list);
        }
        const item = el("li");
        appendFormatted(item, line.slice(2));
        list.append(item);
      } else {
        list = undefined;
        if (!paragraph) {
          paragraph = el("p");
          draftBody.append(paragraph);
        } else {
          paragraph.append(el("br"));
        }
        appendFormatted(paragraph, line);
      }
    }
  }
}

function addPersonalNote(body, note) {
  if (!note || !body.trim()) return body;
  body = body.replace(/\r\n?/g, "\n");
  const afterGreeting = body.search(/\n[\t ]*\n/);
  if (afterGreeting === -1) return body + "\n\n" + note;
  return body.slice(0, afterGreeting) + "\n\n" + note + body.slice(afterGreeting);
}

function matchingPostNote(match, game = "") {
  if (!match) return "";
  const title = displayPostTitle(match.title).replace(/https?:\/\/\S+|(?:^|\s)#[\p{L}\p{N}_]+|\*/gu, " ")
    .replace(/[\s\u200B-\u200F\u202A-\u202E]+/g, " ").trim();
  if (!/\p{L}/u.test(title) || genericPostLabel(title, match.topics)) {
    return game ? `I came across your ${game} contents and thought you might have a fun take on a short video idea we’re working on.` : "";
  }
  const excerpt = title.length > 130 ? title.slice(0, 127).trimEnd() + "…" : title;
  return `I came across your post “${excerpt}” while looking for creators to invite.`;
}

function updateDraft() {
  const { creator, channel, campaignId, matches } = draft;
  const campaign = campaigns.get(campaignId);
  const { templates } = campaign;
  const email = channel === "email";
  const template = templates[channel];
  const topicToken = /\{\{(?:game|content)\}\}/;
  const usesTopic = topicToken.test(template) || (email && topicToken.test(templates.subject));
  const game = draftTopic.value || draftTopicInput.value.trim();
  const subject = personalize(templates.subject, campaign, game).replace(/[\r\n]+/g, " ");
  const rendered = personalize(template, campaign, game);
  $("#draft-personal-note-field").hidden = !email;
  const reference = $("#draft-matching-post");
  const eligiblePosts = email ? matches.filter(item => !game ||
    item.topics.some(topic => topic.toLowerCase() === game.toLowerCase())) : [];
  const match = eligiblePosts.find(item => matchingPostNote(item)) || eligiblePosts[0];
  if (email && !draft.personalNoteEdited) draftPersonalNote.value = matchingPostNote(match, game);
  const body = email ? addPersonalNote(rendered.trim(), draftPersonalNote.value.trim()) : rendered;
  reference.replaceChildren();
  if (match) {
    const title = displayPostTitle(match.title).trim();
    reference.append("Matching post · ", external(genericPostLabel(title, match.topics) || title, match.url));
  }
  reference.hidden = !match;
  draftTopicInput.placeholder = campaign.games[0] || "e.g. Fortnite";
  $("#draft-topic-input-field").hidden = Boolean(draftTopic.options.length) || !usesTopic;
  message = email ? body.replace(/\*\*([^*]+)\*\*/g, "$1").replace(/^- /gm, "• ") : body;
  $("#draft-title").textContent = email ? "Gmail draft" : creator.platform + " DM";
  $("#recipient").textContent = "To · " + (email ? creator.email : creator.handle || creator.name);
  $("#draft-subject").textContent = email ? "Subject · " + subject : "";
  $("#draft-subject").hidden = !email;
  draftBody.replaceChildren();
  copyStatus.textContent = "";
  gmailDraftStatus.textContent = "";
  filledDraftButton.hidden = !email || !gmailStatus?.draftAccess;
  destination.classList.toggle("primary", !email || !gmailStatus?.draftAccess);
  if (email) {
    renderEmail(body);
    const gmail = new URL("https://mail.google.com/mail/");
    gmail.search = new URLSearchParams({ view: "cm", fs: "1", to: creator.email, su: subject });
    destination.href = gmail.href;
    destination.textContent = "Copy message & open Gmail";
    $("#copy-draft").textContent = "Copy formatted message";
    $("#draft-hint").textContent = gmailStatus?.draftAccess
      ? "Open the prefilled draft with your default signature, then review and send in Gmail."
      : "Gmail opens with the recipient and subject. Paste the copied message above your signature, or enable prefilled drafts in Gmail settings.";
  } else {
    draftBody.textContent = body;
    let chat = "";
    if (creator.platform === "Instagram") {
      chat = creator.dm;
      if (!chat && /^@[A-Za-z0-9_.]{1,30}$/.test(creator.handle || "")) {
        chat = "https://ig.me/m/" + creator.handle.slice(1);
      }
    }
    destination.href = chat || creator.profile;
    const target = creator.platform + (chat ? " chat" : " profile");
    destination.textContent = "Copy message & open " + target;
    $("#copy-draft").textContent = "Copy message";
    $("#draft-hint").textContent = chat
      ? "Paste the copied message in the conversation."
      : "On the profile, choose Message if it’s available, then paste the copied draft.";
  }
  const problem = !template.trim() || (email && !templates.subject.trim())
    ? "Add a template for this channel in Campaigns."
    : usesTopic && !game ? "Enter the game to prepare this draft." : "";
  $("#copy-draft").disabled = Boolean(problem);
  filledDraftButton.disabled = Boolean(problem) || gmailDraftPending;
  $("#preview-gmail").hidden = !email;
  $("#preview-gmail").disabled = Boolean(problem);
  if (problem) {
    destination.removeAttribute("href");
    destination.setAttribute("aria-disabled", "true");
    $("#draft-hint").textContent = problem;
  } else {
    destination.removeAttribute("aria-disabled");
  }
}

function draftTopics(creator, matches) {
  return [...new Map([...matches.flatMap(match => match.topics), creator.profileTopic]
    .filter(Boolean).map(topic => [topic.toLowerCase(), topic])).values()];
}

function openDraft(creator, matches, channel) {
  draft = { creator, matches, channel, campaignId: selectedCampaign };
  draftCampaignInput.value = draft.campaignId;
  const topics = draftTopics(creator, matches);
  draftTopic.replaceChildren(...topics.map(topic => new Option(topic, topic)));
  if (topics.length && topicFilter.value) {
    draftTopic.value = topics.find(topic => topic.toLowerCase() === topicFilter.value) || topics[0];
  }
  $("#draft-topic-field").hidden = !topics.length;
  draftTopicInput.value = "";
  draftPersonalNote.value = "";
  updateDraft();
  draftDialog.showModal();
}

async function copyDraft() {
  if ($("#copy-draft").disabled) return;
  try {
    if (draft.channel === "email" && typeof ClipboardItem !== "undefined" && navigator.clipboard?.write) {
      await navigator.clipboard.write([new ClipboardItem({
        "text/html": new Blob([draftBody.innerHTML], { type: "text/html" }),
        "text/plain": new Blob([message], { type: "text/plain" }),
      })]);
    } else {
      await navigator.clipboard.writeText(message);
    }
    copyStatus.textContent = "Message copied.";
  } catch {
    const range = document.createRange();
    range.selectNodeContents(draftBody);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    copyStatus.textContent = "Message selected. Press Ctrl+C or Command+C to copy.";
  }
}

function manualEntry(form) {
  const data = Object.fromEntries([...new FormData(form)].map(([key, value]) => [key, value.trim()]));
  const platform = Object.keys(hosts).find(name => secureUrl(data.post, hosts[name]));
  const post = platform && secureUrl(data.post, hosts[platform]);
  const profile = platform && secureUrl(data.profile, hosts[platform]);
  if (!post || !profile || !data.creator || !data.topic) throw new Error("Enter the creator, topic, and links to a post and profile on the same supported platform.");
  const profilePath = profile.pathname.replace(/\/$/, "");
  let handle = "";
  let dm = "";
  if (platform === "TikTok") {
    if (!/^\/@[\w.]+$/.test(profilePath) || !(/\/video\/\d+$|\/photo\/\d+$/.test(post.pathname) || ["vm.tiktok.com", "vt.tiktok.com"].includes(post.hostname))) {
      throw new Error("Use a TikTok creator profile and a video, photo, or TikTok share link.");
    }
    handle = profilePath.slice(1);
    if (data.dm) {
      const messageUrl = secureUrl(data.dm, ["www.tiktok.com", "tiktok.com"]);
      const id = messageUrl?.searchParams.get("u");
      if (messageUrl?.pathname.replace(/\/$/, "") !== "/messages" || !/^\d{5,25}$/.test(id || "")) {
        throw new Error("Copy the TikTok creator’s Message link, including its u= account ID.");
      }
      dm = "https://www.tiktok.com/messages?" + new URLSearchParams({ lang: "en", u: id });
    }
  } else if (platform === "Instagram") {
    if (!/^\/[\w.]+$/.test(profilePath) || !/^\/(p|reels?|tv)\/[\w-]+\/?$/.test(post.pathname)) {
      throw new Error("Use an Instagram creator profile and a post or reel link.");
    }
    handle = "@" + profilePath.slice(1);
    dm = "https://ig.me/m/" + encodeURIComponent(handle.slice(1));
  } else if (!/^\/(?:@[^/]+|(?:channel|c|user)\/[^/]+)$/.test(profilePath) ||
    !(post.hostname === "youtu.be" || post.searchParams.has("v") || /^\/(shorts|live)\//.test(post.pathname))) {
    throw new Error("Use a YouTube channel link and a video, Short, or live stream link.");
  }
  profile.hash = "";
  profile.search = "";
  post.hash = "";
  const id = post.searchParams.get("v");
  post.search = id ? "?" + new URLSearchParams({ v: id }) : "";
  return {
    id: platform + ":" + profilePath, platform, name: data.creator, handle, profile: profile.href,
    email: data.email, emailSource: data.email ? "Added manually" : "",
    audienceCount: data.audience ? Number(data.audience) : undefined,
    dm, contactCheck: platform === "YouTube" ? profile.href.replace(/\/$/, "") + "/about" : "",
    matches: [{ id: post.href, url: post.href, title: data.title || "View matching content", topics: [data.topic], manual: true }],
  };
}

const healthLabels = {
  healthy: "Healthy", connected: "Connected", unconfigured: "Setup needed", quota: "Quota exhausted",
  credentials: "Access denied", timeout: "Connection timeout", failed: "Check failed", rate_limit: "Rate limited",
  manual: "Browser search",
};
async function refreshHealth() {
  const target = $("#health-results");
  const button = $("#refresh-health");
  target.textContent = "Checking connections…";
  button.disabled = true;
  try {
    const health = await api("/api/health");
    const grid = el("div", "", "health-grid");
    for (const [name, item] of Object.entries({ "App server": health.app, ...health.providers })) {
      const card = el("div", "", "health-item");
      const issue = item.lastSearchIssue;
      card.append(el("strong", name), el("p", healthLabels[item.status] || item.status));
      if (item.message) card.append(el("p", item.message, "muted"));
      if (issue && issue.status !== item.status) card.append(el("p", "Last search · " + issue.message, "muted"));
      if (item.checkedAt) card.append(el("p", prettyDate(item.checkedAt), "muted"));
      grid.append(card);
    }
    target.replaceChildren(grid);
  } catch (error) {
    target.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function populateCampaignInputs() {
  for (const input of [activeCampaignInput, editCampaignInput, draftCampaignInput]) {
    input.replaceChildren(...[...campaigns.values()].map(campaign => new Option(campaign.name, campaign.id)));
  }
  activeCampaignInput.value = selectedCampaign;
  if (draftDialog.open) draftCampaignInput.value = draft.campaignId;
}

function selectCampaign(id, { prefill = true } = {}) {
  const next = campaigns.has(id) ? id : "status-ai";
  if (next === selectedCampaign) return;
  selectedCampaign = next;
  saved = readStore("saved:" + next, []);
  manual = readStore("manual:" + next, []);
  results = importedProfiles = [];
  displayedSearchId = null;
  search = pagingSearch = null;
  youtubeOverflow = new Set();
  showIssues(null);
  moreStatus.textContent = "";
  $("#profile-import-status").hidden = true;
  topicFilter.value = "";
  activeCampaignInput.value = selectedCampaign;
  contactedScope.value = "campaign";
  if (prefill) {
    restoreQuery(campaigns.get(selectedCampaign).games);
    writeStore("campaign", selectedCampaign);
  }
  resultPage = 1;
  if (sheetDedupe.checked && !campaignRoster) refreshCampaignRoster();
  else render();
  if (prefill) restoreSearch({ restoreTopics: false });
}

async function loadCampaigns() {
  let { campaigns: records } = await api("/api/campaigns");
  if (!readStore("campaignTemplatesImported", false)) {
    const overrides = {};
    for (const [id, key] of [["status-ai", "templates"], ["droid-tycoon", "templates:droid-tycoon"]]) {
      const previous = readStore(key, {});
      const templates = Object.fromEntries(Object.keys(templateFields)
        .filter(field => typeof previous[field] === "string").map(field => [field, previous[field]]));
      if (id === "status-ai") {
        if (templates.email !== undefined) templates.email = removePreviousEmailFooter(templates.email);
        if (templates.subject === previousEmailSubject) delete templates.subject;
      }
      if (Object.keys(templates).length) overrides[id] = templates;
    }
    if (Object.keys(overrides).length) {
      ({ campaigns: records } = await api("/api/campaigns/import-legacy", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(overrides),
      }));
    }
    writeStore("campaignTemplatesImported", true);
  }
  for (const campaign of records) campaigns.set(campaign.id, campaign);
  populateCampaignInputs();
  if (!selectedCampaign) selectCampaign(readStore("campaign", "status-ai"), { prefill: false });
  setSearchBusy(searchBusy);
  $("#campaign-error").hidden = true;
}

function editCampaign(id) {
  editingCampaign = id;
  const campaign = campaigns.get(id);
  editCampaignInput.value = id;
  $("#campaign-name").value = campaign?.name || "";
  $("#campaign-games").value = campaign?.games.join(", ") || "";
  for (const [key, field] of Object.entries(templateFields)) field.value = campaign?.templates[key] || "";
  $("#campaign-editor-status").textContent = "";
  campaignForm.hidden = false;
}

function setSidebarCollapsed(collapsed) {
  sidebar.hidden = collapsed;
  document.querySelector(".workspace").classList.toggle("sidebar-collapsed", collapsed);
  sidebarToggle.setAttribute("aria-expanded", String(!collapsed));
  const label = collapsed ? "Expand sidebar" : "Collapse sidebar";
  sidebarToggle.setAttribute("aria-label", label);
  sidebarToggle.title = label;
}

setSidebarCollapsed(readStore("sidebarCollapsed", false));
sidebarToggle.addEventListener("click", () => {
  setSidebarCollapsed(!sidebar.hidden);
  writeStore("sidebarCollapsed", sidebar.hidden);
});
filterToggle.addEventListener("click", () => {
  advancedFilters.hidden = !advancedFilters.hidden;
  filterToggle.setAttribute("aria-expanded", String(!advancedFilters.hidden));
});
activeCampaignInput.addEventListener("change", () => selectCampaign(activeCampaignInput.value));
draftCampaignInput.addEventListener("change", () => {
  draft.campaignId = draftCampaignInput.value;
  updateDraft();
});
editCampaignInput.addEventListener("change", () => editCampaign(editCampaignInput.value));
$("#new-campaign").addEventListener("click", () => {
  editCampaign("");
  $("#campaign-name").focus();
});
$("#refresh-campaign-roster").addEventListener("click", refreshCampaignRoster);
sheetDedupe.addEventListener("change", () => {
  writeStore("hideSheetDuplicates", sheetDedupe.checked);
  resultPage = 1;
  if (sheetDedupe.checked) refreshCampaignRoster();
  else render();
});
campaignForm.addEventListener("submit", async event => {
  event.preventDefault();
  const editing = campaigns.get(editingCampaign);
  const status = $("#campaign-editor-status");
  const controls = [...campaignForm.elements, editCampaignInput, $("#new-campaign")];
  controls.forEach(control => { control.disabled = true; });
  status.textContent = "Saving campaign…";
  try {
    const path = "/api/campaigns" + (editing ? "/" + editing.id : "");
    const games = $("#campaign-games").value;
    const campaign = await api(path, {
      method: editing ? "PUT" : "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        revision: editing?.revision,
        name: $("#campaign-name").value,
        games: games.split(",").map(game => game.trim()).filter(Boolean),
        templates: Object.fromEntries(Object.entries(templateFields).map(([key, field]) => [key, field.value])),
      }),
    });
    campaigns.set(campaign.id, campaign);
    populateCampaignInputs();
    editCampaign(campaign.id);
    status.textContent = "Campaign saved.";
  } catch (error) {
    status.textContent = error.message;
  } finally {
    controls.forEach(control => { control.disabled = false; });
  }
});
$$("[data-close]").forEach(button => button.addEventListener("click", () => button.closest("dialog").close()));
$$("[data-template]").forEach(button => button.addEventListener("click", () => {
  $$("[data-template]").forEach(tab => tab.setAttribute("aria-pressed", String(tab === button)));
  $$("[data-editor]").forEach(editor => { editor.hidden = editor.dataset.editor !== button.dataset.template; });
}));
$$("[data-platform]").forEach(button => button.addEventListener("click", () => {
  platform = button.dataset.platform;
  $$("[data-platform]").forEach(tab => tab.setAttribute("aria-pressed", String(tab === button)));
  firstResultPage();
}));
$("#search-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!searchButton.disabled) searchFor(queryInput.value);
});
queryInput.addEventListener("input", event => renderTikTokSearches(event.currentTarget.value));
for (const [name, button] of Object.entries(moreButtons)) {
  button.addEventListener("click", () => loadMore(name));
}
moreTopic.addEventListener("change", () => {
  moreStatus.textContent = "";
  renderMoreOptions();
});
for (const type of ["click", "auxclick"]) {
  $("#tiktok-topics").addEventListener(type, checkSpreadsheetOnTikTokClick);
  tiktokMore.addEventListener(type, checkSpreadsheetOnTikTokClick);
}
tiktokMore.addEventListener("click", () => {
  moreStatus.textContent = "Choose posts on TikTok, then use Add post manually.";
});
$("#previous-page").addEventListener("click", () => moveResultPage(-1));
$("#next-page").addEventListener("click", () => moveResultPage(1));
renderTikTokSearches(queryInput.value);
$("#email-filter").addEventListener("change", firstResultPage);
englishAudioFilter.addEventListener("change", firstResultPage);
topicFilter.addEventListener("change", firstResultPage);
outreachFilter.addEventListener("change", firstResultPage);
contactedScope.addEventListener("change", firstResultPage);
creatorLookup.addEventListener("input", firstResultPage);
$("#joined-search").addEventListener("input", renderJoined);
for (const button of outreachViewButtons) {
  button.addEventListener("click", () => {
    if (!button.dataset.outreachView) showSaved = false;
    setOutreachView(button.dataset.outreachView);
    if (outreachView === "earlier-results") loadEarlierResults();
    if (outreachView === "joined" || outreachView === "contacted") refreshOutreach().catch(() => {});
    firstResultPage();
    if (outreachView === "contacted") creatorLookup.focus();
  });
}
for (const [channel, input] of Object.entries(markInputs)) {
  input.addEventListener("change", () => updateMark(channel));
}
markDialog.addEventListener("close", () => {
  const id = markContext && accountKey(markContext.creator);
  markContext = undefined;
  if (draftDialog.open) {
    $("#mark-draft").focus();
    return;
  }
  const action = $$(".row-actions").find(item => item.dataset.creator === id);
  if (action) action.focus();
  else focusCurrentView();
});
markDialog.addEventListener("cancel", event => {
  if (markDialog.querySelector("[data-close]").disabled) event.preventDefault();
});
archiveButton.addEventListener("click", () => {
  showSaved = true;
  setOutreachView("");
  firstResultPage();
});
$("#open-templates").addEventListener("click", async () => {
  const editor = $("#templates-dialog");
  const status = $("#campaign-editor-status");
  const newButton = $("#new-campaign");
  campaignForm.hidden = true;
  editCampaignInput.disabled = newButton.disabled = true;
  status.textContent = "Loading campaigns…";
  editor.showModal();
  try {
    await loadCampaigns();
    editCampaign(selectedCampaign);
  } catch (error) {
    status.textContent = error.message;
  } finally {
    editCampaignInput.disabled = newButton.disabled = !campaigns.size;
  }
});
$("#open-health").addEventListener("click", () => {
  $("#health-dialog").showModal();
  if (!$("#refresh-health").disabled) refreshHealth();
});
$("#refresh-health").addEventListener("click", refreshHealth);
$("#open-manual").addEventListener("click", () => {
  if (selectedCampaign) {
    $("#row-status").hidden = true;
    $("#manual-dialog").showModal();
  }
});
$("#manual-form").addEventListener("submit", async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const dialog = $("#manual-dialog");
  const error = $("#manual-error");
  const button = form.querySelector("button[type=submit]");
  const close = dialog.querySelector("[data-close]");
  if (button.disabled) return;
  const campaignId = selectedCampaign;
  button.disabled = close.disabled = true;
  error.hidden = true;
  try {
    const entry = manualEntry(form);
    if (!await checkSpreadsheetBeforeResults()) throw new Error(campaignRosterError);
    if (sheetDedupe.checked) await checkRosterEmail(rosterEmail(entry));
    const updated = mergeCreators([entry, ...manual]);
    if (!writeStore("manual:" + campaignId, updated)) throw new Error("Browser storage is full or unavailable. The post could not be saved.");
    manual = updated;
    form.reset();
    dialog.close();
    topicFilter.value = "";
    firstResultPage();
    if (listedOnCampaignRoster(entry)) {
      const notice = $("#row-status");
      notice.textContent = "Post saved. The spreadsheet filter hides this creator because they’re already listed.";
      notice.hidden = false;
    }
  } catch (problem) {
    error.textContent = problem.message;
    error.hidden = false;
  } finally {
    button.disabled = close.disabled = false;
  }
});
$("#manual-dialog").addEventListener("cancel", event => {
  if (event.currentTarget.querySelector("button[type=submit]").disabled) event.preventDefault();
});

const moveProfileDialog = $("#move-profile-dialog");
const moveProfileForm = $("#move-profile-form");
const moveProfileCampaign = $("#move-profile-campaign");
const moveProfileError = $("#move-profile-error");
let moveProfileContext;

function openMoveProfile(profile, name) {
  moveProfileContext = { id: profile.id, campaignId: selectedCampaign, name };
  $("#move-profile-name").textContent = name + " · " + campaigns.get(selectedCampaign).name;
  const options = [...campaigns.values()].filter(campaign => campaign.id !== selectedCampaign);
  moveProfileCampaign.replaceChildren(new Option("Choose a campaign", ""),
    ...options.map(campaign => new Option(campaign.name, campaign.id)));
  moveProfileError.hidden = true;
  moveProfileDialog.showModal();
}

moveProfileForm.addEventListener("submit", async event => {
  event.preventDefault();
  const { id, name, campaignId } = moveProfileContext;
  const destinationCampaignId = moveProfileCampaign.value;
  const button = moveProfileForm.querySelector("button[type=submit]");
  const close = moveProfileDialog.querySelector("[data-close]");
  button.disabled = close.disabled = moveProfileCampaign.disabled = true;
  moveProfileError.hidden = true;
  try {
    await api("/api/imported-profiles/move", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ creatorId: id, campaignId, destinationCampaignId }),
    });
    if (selectedCampaign === campaignId) importedProfiles = importedProfiles.filter(profile => profile.id !== id);
    moveProfileDialog.close();
    render();
    const notice = $("#row-status");
    notice.textContent = name + " moved to " + campaigns.get(destinationCampaignId).name + ".";
    notice.hidden = false;
    activeCampaignInput.focus();
  } catch (error) {
    moveProfileError.textContent = error.message;
    moveProfileError.hidden = false;
  } finally {
    button.disabled = close.disabled = moveProfileCampaign.disabled = false;
  }
});
moveProfileDialog.addEventListener("cancel", event => {
  if (moveProfileCampaign.disabled) event.preventDefault();
});

const profileImportDialog = $("#profile-import-dialog");
const profileImportForm = $("#profile-import-form");
const profileImportLinks = $("#profile-import-links");
const profileImportTopic = $("#profile-import-topic");
const profileImportNotice = $("#profile-import-status");
const profileImportError = $("#profile-import-error");
$("#open-profile-import").addEventListener("click", () => {
  if (selectedCampaign) profileImportDialog.showModal();
});
profileImportForm.addEventListener("submit", async event => {
  event.preventDefault();
  const campaignId = selectedCampaign;
  const button = profileImportForm.querySelector("button[type=submit]");
  button.disabled = profileImportLinks.disabled = profileImportTopic.disabled = true;
  button.textContent = "Importing profiles…";
  profileImportError.hidden = true;
  profileImportNotice.textContent = "Importing profiles…";
  profileImportNotice.hidden = false;
  try {
    if (!await checkSpreadsheetBeforeResults()) throw new Error(campaignRosterError);
    const previous = new Set([...results, ...manual, ...importedProfiles].map(accountKey));
    const links = profileImportLinks.value;
    const pastedKeys = new Set(links.split(/\r?\n/).map(link => importProfileKey(link.trim().replace(/^-\s+/, ""))).filter(Boolean));
    const knownKeys = new Set([...saved, ...manual].flatMap(importProfileKeys));
    const browserProfiles = [...pastedKeys].filter(key => knownKeys.has(key)).slice(0, 50).map(key => {
      const [platform, path] = key.split(":");
      return "https://www." + platform.toLowerCase() + ".com" + encodeURI(path);
    });
    const outcome = await api("/api/imported-profiles", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ links, browserProfiles, campaignId, profileTopic: profileImportTopic.value.trim() }),
    });
    if (selectedCampaign !== campaignId) return;
    importedProfiles = outcome.profiles;
    profileImportForm.reset();
    profileImportDialog.close();
    const matchesPastedProfile = creator => importProfileKeys(creator).some(key => pastedKeys.has(key));
    const currentMatch = [...results, ...manual, ...importedProfiles].some(matchesPastedProfile);
    const openArchive = !outcome.added && outcome.existing && !currentMatch && saved.some(matchesPastedProfile);
    if (outcome.added) {
      showSaved = false;
      setOutreachView("");
      findResult = creator => !previous.has(accountKey(creator));
      firstResultPage();
    } else if (outcome.existing && (currentMatch || openArchive)) {
      showSaved = Boolean(openArchive);
      setOutreachView("");
      findResult = matchesPastedProfile;
      firstResultPage();
    } else {
      render();
    }
    const notes = [`${outcome.added} added`];
    if (outcome.checked) notes.push(`${outcome.checked} checked for public business email`, `${outcome.found} with an email`);
    if (outcome.manual) notes.push(`${outcome.manual} TikTok ${outcome.manual === 1 ? "profile" : "profiles"} for manual outreach`);
    if (outcome.contacted) notes.push(`${outcome.contacted} already contacted`);
    if (outcome.existing) notes.push(`${outcome.existing} already saved`);
    if (openArchive) notes.push("Opened Saved results");
    if (outcome.duplicates) notes.push(`${outcome.duplicates} duplicate links skipped`);
    if (outcome.invalid.length) notes.push(`invalid links on lines ${outcome.invalid.join(", ")} skipped`);
    const unavailable = outcome.added - outcome.checked - outcome.manual;
    if (unavailable) notes.push(`${unavailable} could not be checked`);
    profileImportNotice.textContent = notes.join(" · ") + (outcome.issue ? ". " + outcome.issue : ".");
  } catch (error) {
    profileImportError.textContent = profileImportNotice.textContent = error.message;
    profileImportError.hidden = false;
  } finally {
    button.disabled = profileImportLinks.disabled = profileImportTopic.disabled = false;
    button.textContent = "Import profiles";
  }
});
const gmailSettingsDialog = $("#gmail-settings-dialog");
const gmailSendDialog = $("#gmail-send-dialog");
const gmailConnectionStatus = $("#gmail-connection-status");
const gmailSendStatus = $("#gmail-send-status");
const gmailSendButton = $("#confirm-gmail-send");
const gmailTest = $("#gmail-send-test");
let gmailPreview;
let gmailPreviewRequest;
let gmailSending = false;

function gmailRequest(path, payload) {
  return api("/api/gmail/" + path, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
  });
}

async function loadGmailStatus() {
  gmailStatus = await api("/api/gmail/status");
  if (draftDialog.open) updateDraft();
  return gmailStatus;
}

function showGmailDraftNotice(message, url) {
  const notice = $("#row-status");
  notice.textContent = message;
  if (url) notice.append(" ", external("Open draft in Gmail", url));
  notice.hidden = false;
}

async function createAndOpenGmailDraft(creator, campaignId, game, personalNote, onError) {
  if (gmailDraftPending) return;
  gmailDraftPending = true;
  filledDraftButton.disabled = true;
  let tab = null;
  try {
    tab = window.open("about:blank", "_blank");
    if (tab) {
      tab.opener = null;
      tab.document.title = "Preparing Gmail draft";
      tab.document.body.textContent = "Preparing Gmail draft…";
    }
  } catch {
    tab?.close();
    tab = null;
  }
  const notice = draftDialog.open ? gmailDraftStatus : null;
  if (notice) notice.textContent = "Preparing Gmail draft…";
  else showGmailDraftNotice("Preparing Gmail draft for " + creator.name + "…");
  try {
    const { url } = await gmailRequest("draft", {
      creator, creatorId: contactKey(creator, statusesFor(campaignId)), campaignId, game, personalNote,
    });
    const link = secureUrl(url, ["mail.google.com"]);
    if (!link || !link.pathname.startsWith("/mail/")) throw new Error("Gmail did not return a link to the draft.");
    if (tab && !tab.closed) tab.location.replace(link.href);
    const message = "Draft created for " + creator.name + ". Send in Gmail, then mark the email sent here.";
    if (notice && draftDialog.open) {
      notice.textContent = message;
      if (!tab || tab.closed) notice.append(" ", external("Open draft in Gmail", link.href));
    } else {
      showGmailDraftNotice(message, !tab || tab.closed ? link.href : "");
    }
  } catch (error) {
    tab?.close();
    onError(error.message);
  } finally {
    gmailDraftPending = false;
    filledDraftButton.disabled = $("#copy-draft").disabled;
  }
}

async function openGmailSettings(feedback = "") {
  const connect = $("#connect-gmail");
  connect.hidden = true;
  gmailConnectionStatus.textContent = "Checking Gmail connection…";
  gmailSettingsDialog.showModal();
  try {
    const { configured, connected, sender, redirectUri, draftAccess } = await loadGmailStatus();
    gmailConnectionStatus.textContent = feedback ? feedback + " " : "";
    gmailConnectionStatus.textContent += connected ? "Connected as " + sender + "."
      : configured ? "Connect " + sender + " to send email from Creator Finder."
      : "Gmail connection needs setup.";
    if (connected) gmailConnectionStatus.textContent += draftAccess
      ? " Creator Finder can open prefilled Gmail drafts."
      : " Reconnect and allow draft creation to open prefilled Gmail drafts.";
    $("#gmail-setup").hidden = configured;
    $("#gmail-redirect").textContent = "OAuth redirect URL · " + redirectUri;
    connect.hidden = !configured;
    connect.textContent = connected ? "Reconnect Gmail" : "Connect Gmail";
  } catch (error) {
    gmailConnectionStatus.textContent = error.message;
  }
}

$("#open-gmail-settings").addEventListener("click", () => openGmailSettings());
filledDraftButton.addEventListener("click", () => {
  if (draft?.channel !== "email" || filledDraftButton.disabled) return;
  const context = draft;
  createAndOpenGmailDraft(context.creator, context.campaignId, draftTopic.value || draftTopicInput.value.trim(),
    draftPersonalNote.value.trim(),
    error => {
      if (draftDialog.open && draft === context) gmailDraftStatus.textContent = error;
      else showGmailDraftNotice(error);
    });
});
$("#connect-gmail").addEventListener("click", async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const { url } = await gmailRequest("connect", {});
    window.location.assign(url);
  } catch (error) {
    gmailConnectionStatus.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

async function prepareGmailPreview() {
  const context = draft;
  const request = Symbol();
  gmailPreviewRequest = request;
  const { creator, campaignId } = context;
  const test = gmailTest.checked;
  const meta = $("#gmail-send-meta");
  const frame = $("#gmail-send-body");
  gmailPreview = undefined;
  gmailSendButton.disabled = gmailTest.disabled = true;
  gmailSendButton.textContent = test ? "Send test email" : "Send email";
  meta.hidden = frame.hidden = true;
  gmailSendStatus.textContent = "Preparing the email and Gmail signature…";
  try {
    const status = await api("/api/gmail/status");
    if (!status.connected) throw new Error("Open Gmail settings in Creator Finder to connect your account.");
    const preview = await gmailRequest("preview", {
      creator, creatorId: contactKey(creator, statusesFor(campaignId)), campaignId,
      game: draftTopic.value || draftTopicInput.value.trim(), personalNote: draftPersonalNote.value.trim(), test,
    });
    if (draft !== context || !gmailSendDialog.open || gmailPreviewRequest !== request) return;
    gmailPreview = preview;
    meta.textContent = "From · " + preview.from + "\nTo · " + preview.to + "\nSubject · " + preview.subject;
    frame.srcdoc = preview.html;
    meta.hidden = frame.hidden = false;
    gmailSendStatus.textContent = test ? "This test goes only to your inbox." : "Review the recipient and campaign before sending.";
    gmailSendButton.disabled = false;
  } catch (error) {
    if (gmailSendDialog.open && gmailPreviewRequest === request) gmailSendStatus.textContent = error.message;
  } finally {
    if (gmailPreviewRequest === request) gmailTest.disabled = false;
  }
}

$("#preview-gmail").addEventListener("click", () => {
  if (draft?.channel !== "email") return;
  gmailTest.checked = false;
  gmailSendDialog.showModal();
  prepareGmailPreview();
});
gmailTest.addEventListener("change", prepareGmailPreview);
gmailSendButton.addEventListener("click", async () => {
  if (gmailSending || !gmailPreview) return;
  gmailSending = true;
  const close = gmailSendDialog.querySelector("[data-close]");
  gmailSendButton.disabled = gmailTest.disabled = close.disabled = true;
  gmailSendStatus.textContent = "Sending with Gmail…";
  try {
    const { test } = await gmailRequest("send", { id: gmailPreview.id });
    gmailSendStatus.textContent = test ? "Test email sent to your inbox." : "Email sent and marked as emailed for this campaign.";
    if (!test) await refreshOutreach().catch(() => {});
  } catch (error) {
    gmailSendStatus.textContent = error.message;
  } finally {
    gmailPreview = undefined;
    gmailSending = close.disabled = false;
    gmailTest.disabled = false;
  }
});
gmailSendDialog.addEventListener("cancel", event => {
  if (gmailSending) event.preventDefault();
});
const gmailFeedback = new URLSearchParams(window.location.search).get("gmail");
if (gmailFeedback) {
  history.replaceState(null, "", window.location.pathname);
  openGmailSettings(gmailFeedback === "connected" ? "Google authorization completed." :
    "Gmail authorization could not be completed. Check the account and OAuth settings, then reconnect.");
}

draftTopic.addEventListener("change", updateDraft);
draftTopicInput.addEventListener("input", updateDraft);
draftPersonalNote.addEventListener("input", () => {
  draft.personalNoteEdited = true;
  updateDraft();
});
$("#copy-draft").addEventListener("click", copyDraft);
$("#mark-draft").addEventListener("click", () => openMark(draft.creator, draft.campaignId));
destination.addEventListener("click", copyDraft);
window.addEventListener("focus", () => refreshOutreach().catch(() => {}));
document.addEventListener("focusout", event => {
  if (renderOnSelectExit && event.target.matches(refreshedSelects)) setTimeout(render, 0);
});
render();
refreshOutreach().catch(() => {});
if (!gmailFeedback) loadGmailStatus().catch(() => {});
loadCampaigns().catch(error => {
  const notice = $("#campaign-error");
  notice.textContent = error.message + " Open Campaigns to retry.";
  notice.hidden = false;
}).finally(restoreSearch);
