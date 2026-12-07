// The folders map (Settings → Folders → Open, or Set up folders on the start screen): the
// folders as one flow, from the office's Google Drive folders through Smart Explorer to
// ProPresenter and RunsheetPilot. Folders are added, named and taken out here, a loop's video
// folder is chosen here, and Save saves them as Settings' Save does. A row of the map with no
// folders yet shows dashed examples, so the map always explains itself.
// Design: docs/superpowers/specs/2026-11-09-how-it-works-guide-design.md
const HOW_MAC = /Mac/.test(navigator.platform);
const howExample = (name, loop) => ({ path: name, name: loop ? name + " loop" : name, rename: !loop, render: loop,
  output: loop ? "Loop videos" : "", example: true });
const HOW_SLIDES = ["Preach", "Announcements", "Service slides"].map((n) => howExample(n, false));
const HOW_LOOPS = ["Pre-service", "Post-service"].map((n) => howExample(n, true));
const HOW_OFFICE = [
  { key: "new", label: "New announcement" },
  { key: "swap", label: "Change or remove one" },
  { key: "both", label: "Used in two places" },
  { key: "loop", label: "Birthday screen" },
];
const HOW_SETUP = [
  { key: "c1", label: "1. Google Drive" },
  { key: "c2", label: "2. Smart Explorer" },
  { key: "c3", label: "3. ProPresenter" },
];
const HOW_JOBS = "new swap both loop";
let howPicked = "", howLanes = null, howBefore = "";

const howName = (r) => r.name.trim() || folderName(r.path);
// The end of a path, "…\Drive\Announcements" (the whole of it shows on hover).
function howShort(p) {
  const sep = p.includes("\\") ? "\\" : "/", parts = p.replace(/[\\/]+$/, "").split(/[\\/]/);
  return parts.length > 3 ? "…" + sep + parts.slice(-2).join(sep) : p;
}
function howPath(p, cls) {
  const e = make("small", cls, howShort(p));
  e.title = p;
  return e;
}
const howSame = (a, b) => !!a && !!b && folderKey(a) === folderKey(b);
const howState = () => JSON.stringify({ rows: watchRows, on: els.wOn.checked });

// The map's two rows: slide folders (named, or as they are, then copied for ProPresenter) and
// loop folders (made into videos), with examples for a row that has none. A folder named and
// made into a video is in both. outputs: the folders the videos go to, each once (ProPresenter
// links each once). slide and loop are the folders the office's buttons talk about.
const howSlide = (r) => r.rename || !r.render;
function howRead(rows) {
  const slides = rows.filter(howSlide), loops = rows.filter((r) => r.render);
  const l = { slides: slides.length ? slides : HOW_SLIDES, loops: loops.length ? loops : HOW_LOOPS, outputs: [] };
  for (const r of l.loops) {
    const key = folderKey(r.output);
    let out = l.outputs.find((o) => o.key === key);
    if (!out) l.outputs.push(out = { key, path: cleanFolder(r.output), rows: [] });
    out.rows.push(r);
  }
  l.slide = l.slides.find((r) => /announce|notice/i.test(howName(r))) || l.slides[0];
  l.loop = l.loops.find((r) => /post|end/i.test(howName(r))) || l.loops[l.loops.length - 1];
  return l;
}

// An element the office's and set-up buttons light up: on lists the buttons it belongs to.
function hm(tag, cls, on) {
  const e = make(tag, cls);
  if (on !== undefined) e.dataset.on = on;
  return e;
}

function at(e, col, row) {
  e.style.gridColumn = col;
  e.style.gridRow = row;
  return e;
}

// A folder in the Google Drive column: its name to type over, where it is, and × to take
// it out of this row of the map (out of Smart Explorer once it is in neither).
function howFolder(r, lane, on, bad) {
  // Set it up's step 2 lights what is changed here: the names, + Add a folder and where videos go.
  const c = hm("div", "hm-chip hm-out" + (r.example ? " ghost" : "") + (howSame(bad, r.path) ? " bad" : ""), r.example ? on : `c2 ${on}`);
  if (r.example) {
    c.title = "An example: add your own with + Add a folder";
    c.append(make("b", "", r.name));
    return c;
  }
  const top = make("div", "hm-top"), name = make("input"), x = make("button", "hm-x", "×");
  name.type = "text";
  name.value = r.name;
  name.spellcheck = false;
  name.setAttribute("aria-label", "Name for " + r.path);
  name.oninput = () => { r.name = name.value; c.classList.remove("bad"); howNames(r); };
  x.type = "button";
  x.setAttribute("aria-label", `Take ${howName(r)} off the map`);
  x.onclick = () => {
    // Out of this row only: a folder named and made into a video stays in the other row.
    const other = lane === "loop" ? r.rename : r.render;
    if (lane === "loop") r.render = false; else r.rename = false;
    if (!other) watchRows.splice(watchRows.indexOf(r), 1);
    renderFolders();
  };
  top.append(name, x);
  c.append(top, howPath(r.path));
  if (lane === "loop") return c;
  // Unticked: its files are copied for ProPresenter as they are (a countdown, say).
  const naming = make("label", "hm-weekly"), tick = make("input");
  tick.type = "checkbox";
  tick.checked = !!r.rename;
  tick.onchange = () => { r.rename = tick.checked; renderFolders(); };
  naming.append(tick, make("span", "", "Name new files"));
  c.append(naming);
  return c;
}

// Where a folder's name shows elsewhere on the map, as it is typed.
function howLabel(r, cls, ext = "") {
  const e = make("b", cls, howName(r) + ext);
  e.dataset.name = String(watchRows.indexOf(r));
  e.dataset.ext = ext;
  return e;
}

function howNames(r) {
  const i = String(watchRows.indexOf(r));
  document.querySelectorAll("#howMap [data-name]").forEach((e) => {
    if (e.dataset.name === i) e.textContent = howName(r) + e.dataset.ext;
  });
}

// One loop's video in the ProPresenter column: a smart playlist like the slide folders', on
// the folder this video goes to. Each video has its own folder, so two can go to two places.
function howVideo(r, l, bad) {
  const out = cleanFolder(r.output);
  const box = hm("div", "hm-videos hm-in pp" + (r.example ? " ghost" : "") + (!r.example && !out ? " need" : "")
    + (howSame(bad, out) ? " bad" : ""), `c3${r.example ? "" : " c2"} loop${r === l.loop ? " both" : ""}`);
  const where = make("small", "hm-vfolder", "Smart playlist: " + (out ? folderName(out) : "no folder yet"));
  where.title = out;
  box.append(howLabel(r, "hm-vtitle", ".mp4"), where);
  if (r.example) return box;
  const pick = inDialog($("howMsg"), () => howOutput(r));
  if (out) box.append(linkButton("Change folder", pick));
  else {
    const b = make("button", "hm-add", "Choose a folder for this video");
    b.type = "button";
    b.onclick = pick;
    box.append(b);
  }
  return box;
}

// A slide folder's local copy, in the ProPresenter column: the folder on this computer its
// smart playlist links. Only Smart Explorer writes there, so ProPresenter only ever sees a file
// under its final name, and nothing changes during a service. A new folder's copy is made on Save.
function howCopy(r) {
  if (r.example) return "";
  if (cleanFolder(r.copy_to || "")) return cleanFolder(r.copy_to);
  const root = (watchState || {}).copy_root || "", sep = root.includes("\\") ? "\\" : "/";
  const safe = howName(r).replace(/[<>:"/\\|?*\x00-\x1f]/g, "").replace(/\s+/g, " ").replace(/^[ .]+|[ .]+$/g, "") || "Folder";
  return root ? root + sep + safe : "";
}

function howTarget(r, on, bad) {
  const dest = howCopy(r), saved = !r.example && !!cleanFolder(r.copy_to || "");
  const box = hm("div", "hm-videos hm-in pp" + (r.example ? " ghost" : "") + (howSame(bad, dest) ? " bad" : ""),
    `c3${r.example ? "" : " c2"} ${on}`);
  const where = make("small", "hm-vfolder", "Link this folder: " + (r.example ? howName(r) : folderName(dest)));
  where.title = dest;
  box.append(howLabel(r, "hm-vtitle"), where);
  if (r.example) return box;
  if (dest) box.append(howPath(dest, "hm-hint"));
  if (!saved) box.append(make("small", "hm-hint", "Made on this computer when you save."));
  box.append(linkButton("Change folder", inDialog($("howMsg"), () => howCopyTo(r, dest))));
  const old = ((watchState || {}).old_moves || {})[r.path];
  if (old) {  // 0.8's drop folder: no longer used, and nothing moves its files back
    box.append(make("small", "hm-hint", `Smart Explorer 0.8 moved named files to ${folderName(old.folder)}`
      + (old.count ? ` (${plural(old.count, "file")} still there)` : "")
      + ". That folder isn't used now: point the smart playlist at the folder above instead."));
  }
  return box;
}

async function howCopyTo(r, now) {
  const path = await howPick(now);
  if (!path) return;
  r.copy_to = path;
  say($("howMsg"), "");
  renderFolders();
}

function howAddButton(lane) {
  const b = hm("button", "hm-add", "c1 c2");
  b.type = "button";
  b.textContent = "+ Add a folder";
  b.onclick = inDialog($("howMsg"), () => howAdd(lane));
  return b;
}

// The whole map, from watchRows as they stand. bad: a folder to mark (Save found it wrong).
function howDraw(bad) {
  const l = howLanes = howRead(watchRows), grid = make("div", "hm-grid");
  for (const c of [1, 3, 5]) grid.append(at(make("div", "hm-zone"), c, "1 / 4"));
  for (const [c, title, sub] of [[1, "Google Drive", HOW_MAC ? "Syncs to this Mac" : "Syncs to this PC"],
    [3, "Smart Explorer", "Runs by itself on this computer"], [5, "ProPresenter", "Smart playlists"]]) {
    const h = at(make("div", "hm-head"), c, 1);
    h.append(make("b", "", title), make("small", "", sub));
    grid.append(h);
  }

  // Slide folders: named in Google Drive, once, then copied to a folder on this computer that
  // ProPresenter links. Each place has its own colour: Google Drive blue, Smart Explorer purple,
  // ProPresenter green.
  const from = at(make("div", "hm-col drive"), 1, 2), to = at(make("div", "hm-col"), 5, 2);
  for (const r of l.slides) {
    const on = r === l.slide ? "new swap both" : "", a = howFolder(r, "slide", `c1 ${on}`, bad), b = howTarget(r, on, bad);
    if (r === l.slide) [a.dataset.flow, b.dataset.flow] = ["slide-drive", "slide-pp"];
    from.append(a);
    to.append(b);
  }
  from.append(howAddButton("slide"));
  const real = l.slides.filter((r) => !r.example), asIs = real.length && real.every((r) => !r.rename);
  const names = at(hm("div", "hm-box se", "c2 new swap both"), 3, 2);
  names.append(make("b", "", asIs ? "Copies each file as it is" : "Names each new file in Google Drive"),
    make("span", "", asIs ? "Its name stays as the office gave it" : "IMG_2231.png becomes Welcome Home.png, where the office sees it"),
    make("span", "", "Then copies it to this computer for ProPresenter. Removals wait until after a service."),
    howSlot("slide-se"));
  grid.append(from, names, to);

  // Loop folders: two steps, because the video ends up in another folder.
  const lfrom = at(make("div", "hm-col drive"), 1, 3), steps = at(make("div", "hm-steps"), 3, 3), lto = at(make("div", "hm-col"), 5, 3);
  for (const r of l.loops) {
    const c = howFolder(r, "loop", `c1 loop${r === l.loop ? " both" : ""}`, bad);
    if (r === l.loop) c.dataset.flow = "loop-drive";
    lfrom.append(c);
  }
  lfrom.append(howAddButton("loop"));
  [["Step 1", "Makes one video", "From all its screens"], ["Step 2", "Saves the video", "To a different folder"]].forEach(([step, title, sub], n) => {
    const s = hm("div", "hm-box se" + (n ? " hm-in hm-near" : ""), "c2 loop both");
    s.append(make("small", "", step), make("b", "", title), make("span", "", sub), howSlot(n ? "loop-save" : "loop-make"));
    steps.append(s);
  });
  for (const r of l.loops) {
    const v = howVideo(r, l, bad);
    if (r === l.loop) v.dataset.flow = "loop-pp";
    lto.append(v);
  }
  grid.append(lfrom, steps, lto);

  const office = hm("div", "hm-band", HOW_JOBS), lines = make("span");
  lines.append(make("span", "", "drops each slide or screen in the right Google Drive folder, and deletes old ones."),
    make("span", "", "Used in two places? Drop it in both. Everything below happens by itself."));
  office.append(make("b", "", "The office"), lines);
  const rp = hm("div", "hm-band", HOW_JOBS);
  rp.append(make("b", "", "RunsheetPilot"), make("span", "", "reads the file names and puts the right screens into Sunday's playlist in ProPresenter"));
  // A moving file starts on the arrow under the office and ends on the one above RunsheetPilot.
  const down = hm("div", "hm-down", HOW_JOBS), up = hm("div", "hm-down hm-right", HOW_JOBS);
  [down.dataset.flow, up.dataset.flow] = ["office", "rp"];
  $("howMap").replaceChildren(office, down, grid, up, rp);
  $("howNote").textContent = "Add folders with + Add a folder: slide folders in the top row, loop folders in the bottom one."
    + (l.slides[0].example || l.loops[0].example ? " Dashed ones are examples." : "");
  howShow();
  howFlow();
}

// ---------- the moving files: what happens to one new file, shown on the map ----------
// A file leaves the office, lands in its Google Drive folder, is named by Smart Explorer,
// reaches ProPresenter's folder and RunsheetPilot. Loops: a screen becomes the video.
// Positions are read from the map each frame, so typing, scrolling and resizing never
// leave a file floating. Off for anyone who asked their computer for less motion.
const HOW_MOVE = 750, HOW_GAP = 1400;  // ms to travel between two places; pause before the next file
let howFlowRaf = 0;

// Where a moving file waits in one of Smart Explorer's boxes, under its words rather than on them.
function howSlot(flow) {
  const s = make("span", "hm-slot");
  s.dataset.flow = flow;
  s.setAttribute("aria-hidden", "true");
  return s;
}

function howLaneStops(kind, l) {
  if (kind === "slide") {
    const r = l.slide, named = r.example || r.rename;
    const before = named ? "IMG_2231.png" : "Countdown 5min.mp4", after = named ? "Welcome Home.png" : before;
    return [{ at: "office", hold: 500, label: before }, { at: "slide-drive", hold: 900, label: before },
      { at: "slide-se", hold: 1500, label: after, work: named ? "Naming…" : "Copying…" },
      { at: "slide-pp", hold: 1000, label: after }, { at: "rp", hold: 500, label: after, out: true }];
  }
  const video = howName(l.loop) + ".mp4";
  return [{ at: "office", hold: 500, label: "Welcome.png" }, { at: "loop-drive", hold: 900, label: "Welcome.png" },
    { at: "loop-make", hold: 1400, label: video, work: "Making video…" }, { at: "loop-save", hold: 700, label: video },
    { at: "loop-pp", hold: 1000, label: video }, { at: "rp", hold: 500, label: video, out: true }];
}

// Which files move: the office's button picks one, otherwise both take turns.
function howLanesShown() {
  return { new: ["slide"], swap: ["slide"], loop: ["loop"] }[howPicked] || ["slide", "loop"];
}

function howFlow() {
  cancelAnimationFrame(howFlowRaf);
  const map = $("howMap");
  map.querySelectorAll(".hm-file").forEach((e) => e.remove());
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const tokens = {}, t0 = performance.now();
  for (const kind of ["slide", "loop"]) {
    const t = make("div", "hm-file hm-file-" + kind);
    t.setAttribute("aria-hidden", "true");
    t.append(make("i"), make("span"));
    map.append(t);
    tokens[kind] = t;
  }
  let lit = [];
  // A place's middle on the map, and what lights up when a file is there (a slot's box, an
  // arrow's band). The two arrows sit 90px in from the left and 104px in from the right (style.css).
  const place = (sel) => {
    const e = map.querySelector(`[data-flow="${sel}"]`);
    if (!e || e.closest(".how-dim")) return null;
    const m = map.getBoundingClientRect(), r = e.getBoundingClientRect(), y = r.top - m.top + map.scrollTop + r.height / 2;
    const left = r.left - m.left + map.scrollLeft;
    if (sel === "office") return { e: e.previousElementSibling, x: left + 90, y };
    if (sel === "rp") return { e: e.nextElementSibling, x: left + r.width - 104, y };
    return { e: e.classList.contains("hm-slot") ? e.parentElement : e, x: left + r.width / 2, y };
  };
  const frame = (now) => {
    if (!$("how").open || !map.isConnected) return;
    const shown = howLanesShown(), turn = [], glow = new Set(), busy = new Set();
    // One cycle: each shown lane in turn, so the eye follows one file at a time.
    const plans = shown.map((kind) => {
      const stops = howLaneStops(kind, howLanes), ms = stops.reduce((n, s) => n + s.hold, 0) + HOW_MOVE * (stops.length - 1);
      return { kind, stops, ms };
    });
    const cycle = plans.reduce((n, p) => n + p.ms + HOW_GAP, 0);
    let t = (now - t0) % cycle;
    for (const kind of ["slide", "loop"]) tokens[kind].style.opacity = "0";
    for (const p of plans) {
      if (t >= p.ms + HOW_GAP) { t -= p.ms + HOW_GAP; continue; }
      if (t < p.ms) turn.push([p, t]);
      break;
    }
    for (const [p, at] of turn) {
      const pts = p.stops.map((s) => place(s.at)), last = pts.length - 1;
      if (pts.some((q) => !q)) continue;  // dimmed by a set-up step, or not drawn
      let left = at, i = 0, x = pts[0].x, y = pts[0].y, label = p.stops[0].label, alpha = 1;
      for (; i < p.stops.length; i++) {
        const s = p.stops[i];
        if (left < s.hold) {  // waiting here
          [x, y, label] = [pts[i].x, pts[i].y, s.label];
          if (i === 0) alpha = Math.min(1, left / 250);
          if (s.out) alpha = Math.max(0, 1 - left / s.hold);
          glow.add(pts[i].e);
          if (s.work && left < s.hold * .55) { label = s.work; busy.add(pts[i].e); }
          break;
        }
        left -= s.hold;
        if (i === last) break;
        if (left < HOW_MOVE) {  // on the way to the next place
          const k = left / HOW_MOVE, e = k < .5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2;
          x = pts[i].x + (pts[i + 1].x - pts[i].x) * e;
          y = pts[i].y + (pts[i + 1].y - pts[i].y) * e;
          label = s.label;
          break;
        }
        left -= HOW_MOVE;
      }
      const tok = tokens[p.kind];
      tok.style.opacity = String(alpha);
      tok.style.transform = `translate(${x}px, ${y}px) translate(-50%, -50%)`;
      if (tok.lastChild.textContent !== label) tok.lastChild.textContent = label;
      tok.classList.toggle("hm-working", /…$/.test(label));
    }
    for (const e of new Set([...lit, ...glow])) {
      e.classList.toggle("hm-hit", glow.has(e));
      e.classList.toggle("hm-busy", busy.has(e));
    }
    lit = [...glow];
    howFlowRaf = requestAnimationFrame(frame);
  };
  howFlowRaf = requestAnimationFrame(frame);
}

// A folder from the computer's folder window (in a plain browser, a pasted path). at: where
// the window opens, "drive" (the office's Google Drive folders) or a folder.
async function howPick(at = "drive") {
  if (!window.pywebview) return cleanFolder(prompt("Paste the folder's path") || "");
  return cleanFolder((await api("pick-folder?at=" + encodeURIComponent(at))).folder || "");
}

// Service times filled in with the first folder: Sunday 9:20am to 3pm and Friday 6 to 9pm.
// Changes then wait until after them; they can be changed in Settings.
const HOW_TIMES = [{ day: 6, from: "09:20", to: "15:00" }, { day: 4, from: "18:00", to: "21:00" }];

// Adds a folder to a row of the map. A loop starts with the folder the other videos go to.
async function howAdd(lane) {
  const path = await howPick();
  if (!path) return;
  const first = !watchRows.length && !watchTimes.length;
  let row = watchRows.find((r) => howSame(r.path, path));
  if (!row) {
    if (watchRows.length >= MAX_FOLDERS) throw new Error(`Smart Explorer can watch up to ${MAX_FOLDERS} folders.`);
    const outs = new Map(watchRows.filter((r) => r.render && cleanFolder(r.output)).map((r) => [folderKey(r.output), cleanFolder(r.output)]));
    row = { path, name: folderName(path), rename: false, render: false, output: outs.size === 1 ? [...outs.values()][0] : "",
      copy_to: "" };
    watchRows.push(row);
  }
  if (lane === "loop") row.render = true; else row.rename = true;
  say($("howMsg"), "");
  if (first) {
    watchTimes = HOW_TIMES.map((t) => ({ ...t }));
    renderTimes();
    say($("howMsg"), "Service times are set to Sunday 9:20am to 3pm and Friday 6 to 9pm: no changes reach ProPresenter "
      + "during them, only new files. Change them in Settings, under Folders.");
  }
  renderFolders();
}

// Where one loop's video goes: only that loop's, so the loops can go to different folders.
async function howOutput(r) {
  const path = await howPick(cleanFolder(r.output) || "");  // on this computer, not in Google Drive
  if (!path) return;
  r.output = path;
  say($("howMsg"), "");
  renderFolders();
}

// "Pre-service, Post-service or both"
function howEither(names) {
  return names.length === 1 ? names[0] : names.length === 2 ? `${names[0]}, ${names[1]} or both` : "the loop folders it belongs in";
}

// What one of the office's buttons says.
function howJob(key, l) {
  // The folder the office sees in Drive: it drops files there, and sees them named there.
  const a = howName(l.slide), drop = l.slide.example ? a : folderName(l.slide.path);
  const loopDrop = folderName(l.loop.path);
  return {
    new: `Drop it in ${drop} in Google Drive. Smart Explorer names it there, so you see the new name too, then copies it for ProPresenter: it shows up in the ${a} playlist, ready for RunsheetPilot.`,
    swap: `Delete the old file from ${drop} and drop the new one in. It gets a proper name like any new file, and the old one leaves the playlist (after the service, if one is on). Removing one? Just delete it from ${drop}.`,
    both: `Drop it in both ${drop} and ${loopDrop}. The one in ${drop} gets named and copied for ProPresenter, and the one in ${loopDrop} goes into its video.`,
    loop: `It isn't an announcement, it's for the loop: drop it in ${howEither(l.loops.map((r) => folderName(r.path)))}, and delete it when it's finished with. The video is remade by itself, never during service times.`,
  }[key];
}

// The folders ProPresenter links to: the local copies, and where the videos go. Never a
// Google Drive folder.
function howPlaylists(l) {
  const list = make("ul", "how-paths");
  const add = (name, path) => {
    const li = make("li");
    li.append(make("b", "", name));
    if (path) li.append(make("small", "", path));
    list.appendChild(li);
  };
  l.slides.forEach((r) => add(howName(r), !r.example && howCopy(r)));
  l.outputs.filter((o) => o.path).forEach((o) => add(folderName(o.path), !o.rows[0].example && o.path));
  return list;
}

// What one of the set-up buttons says, as numbered steps (a step can be text plus a list).
function howSteps(key, l) {
  if (key === "c1") {
    return [`Click the Google Drive icon ${HOW_MAC ? "in the menu bar" : "near the clock"}, then the gear, then Preferences.`,
      "Click My Computer, then Add folder, and pick the folder.",
      "Tick Sync with Google Drive and confirm.",
      "Do this for every folder in the Google Drive column. A folder already in My Drive needs none of this.",
      "Don't sync the folders in the ProPresenter column (ProPresenter Media, and where the videos go): they stay on this computer."];
  }
  if (key === "c2") {
    return [...(status.has_key ? [] : ["Paste your OpenRouter key at the top of Settings and click Test key. Naming needs it; copies and videos don't."]),
      "Slide folders: click + Add a folder in the top row and pick the folder the office drops files in. Each gets its own copy on this computer, shown in the ProPresenter column.",
      "Untick Name new files for a folder whose files are already named (a countdown, say): they're copied as they are.",
      "Loop folders: click + Add a folder in the bottom row, then Choose a folder for this video in the ProPresenter column: one outside Google Drive.",
      "Type over a name to change it. A loop's name is its video's name, which RunsheetPilot looks for.",
      "Tick Watch these folders by itself, then click Save. Smart Explorer then also starts with the computer.",
      "Service times are in Settings, under Folders: during them only new files reach ProPresenter, nothing is changed or removed."];
  }
  const steps = ["Do this outside a service: clicking an item in the Media Bin can put it live.",
    "In ProPresenter's Media Bin, click + at the lower left, then click New Smart Playlist.",
    ["Choose the folder. Do this once for each:", howPlaylists(l)]];
  const drives = [...l.slides, ...l.loops].filter((r) => !r.example);
  if (drives.length) steps.push(`Don't link ${[...new Set(drives.map((r) => folderName(r.path)))].join(" or ")} in Google Drive: only the folders above.`);
  steps.push("RunsheetPilot finds these playlists by itself.");
  return steps;
}

// What is lit, which button is pressed, and what it says.
function howShow() {
  document.querySelectorAll(".how-row button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.key === howPicked)));
  document.querySelectorAll("#howMap [data-on]").forEach((e) =>
    e.classList.toggle("how-dim", !!howPicked && !e.dataset.on.split(" ").includes(howPicked)));
  const out = $("howOut");
  if (!howPicked) return out.replaceChildren();
  if (!howPicked.startsWith("c")) return out.replaceChildren(make("p", "", howJob(howPicked, howLanes)));
  const list = make("ol");
  for (const step of howSteps(howPicked, howLanes)) {
    const li = make("li");
    li.append(...[].concat(step));
    list.appendChild(li);
  }
  out.replaceChildren(list);
}

function howButtons(box, list) {
  box.replaceChildren(...list.map(({ key, label }) => {
    const b = make("button", "", label);
    b.type = "button";
    b.dataset.key = key;
    b.onclick = () => { howPicked = howPicked === key ? "" : key; howShow(); };
    return b;
  }));
}

// On top of Settings, which stays open: the map changes Settings' folders, and Cancel puts them back.
function howOpen() {
  howBefore = howState();
  howPicked = "";
  $("howOn").checked = els.wOn.checked;
  say($("howMsg"), "");
  $("how").showModal();
  howDraw();
}

function howCancel() {
  if (howState() !== howBefore && !confirm("Close without saving your changes to the folders?")) return;
  const was = JSON.parse(howBefore);
  watchRows = was.rows;
  els.wOn.checked = was.on;
  els.wFields.hidden = !was.on;
  $("how").close();
  renderFolders();
}

async function howSave() {
  if (!watchState || !watchFilled) throw new Error("Smart Explorer couldn't read its folder settings. Close Settings and open it again.");
  if (!(await saveWatch())) return;
  $("how").close();
  renderFolders();
  say(els.keymsg, "Folders saved.");
}

howButtons($("howOffice"), HOW_OFFICE);
howButtons($("howSetup"), HOW_SETUP);
$("howOpen").onclick = howOpen;
$("autoOpen").onclick = guarded(async () => { await els.gear.onclick(); howOpen(); });
$("howCancel").onclick = howCancel;
$("how").addEventListener("cancel", (e) => { e.preventDefault(); howCancel(); });  // Escape
$("how").querySelector("form").onsubmit = (e) => e.preventDefault();  // Enter in a name box must not close the map
$("howSave").onclick = inDialog($("howMsg"), howSave);
$("howOn").onchange = () => { els.wOn.checked = $("howOn").checked; els.wFields.hidden = !els.wOn.checked; };
