// The Sunday check on the start screen: while watching is on, is everything ready for the
// service? One line per folder, a tick only for what sunday.py could see for itself, the
// start-up note ("Since Friday: …"), the pre-service check and what changed this week.
// It follows showWatch, every 5 seconds while watching is on.
const SUN_ICONS = {  // stroked 24×24 paths
  ok: "M5 12.5l4.2 4.2L19 7",
  warn: "M12 4l9 16H3zM12 10v4.5M12 17.5v.01",
  bad: "M7 7l10 10M17 7L7 17",
  work: "M12 4a8 8 0 1 0 8 8M12 8v4l3 2",
  unknown: "M9.2 9a3 3 0 1 1 4.3 2.7c-.9.5-1.5 1.2-1.5 2.3M12 17.5v.01",
};
const SUN_CHECK = { true: "ok", false: "bad", null: "unknown" };

function sunIcon(state) {
  const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg"), path = document.createElementNS(ns, "path");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  path.setAttribute("d", SUN_ICONS[state] || SUN_ICONS.unknown);
  svg.appendChild(path);
  return svg;
}

$("sunMore").onclick = () => {
  const open = $("sunday").classList.toggle("open");
  $("sunMore").textContent = open ? "Hide details" : "Details";
};

$("sunCheckNow").onclick = guarded(async () => {
  await api("watch/check", {});
  toast("Checking: the list updates in a few seconds.");
});

// Clear them: the office emptied a Drive folder on purpose, so ProPresenter's copy goes too.
async function sunClear(r) {
  if (!confirm(`${r.name} is empty in Google Drive. Remove its files from ProPresenter's copy too? `
    + "They're kept for 30 days in Smart Explorer's Removed folder.")) return;
  await api("watch/clear", { path: r.path });
  toast(`${r.name}: its copies are being cleared.`);
}

function sunRow(r) {
  const li = make("li", "sun-" + r.state), dot = make("span", "sun-dot");
  dot.append(sunIcon(r.state));
  li.append(dot, make("b", "", r.name), make("span", "sun-pill", r.short || r.text));
  const more = make("small", "sun-more", [r.text, r.detail].filter(Boolean).join(" · "));
  if (r.clear) more.append(" ", linkButton("Clear them", guarded(() => sunClear(r))));
  li.append(more);
  if (r.clear) li.classList.add("sun-act");  // the button shows without Details
  return li;
}

function sunCheck(c) {
  $("sunCheck").hidden = !c;
  if (!c) return;
  const at = new Date(c.at * 1000);
  $("sunCheckWhen").textContent = "· checked " + at.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  $("sunCheckLines").replaceChildren(...c.lines.map((l) => {
    const li = make("li", "sun-" + SUN_CHECK[String(l.ok)]);
    li.append(sunIcon(SUN_CHECK[String(l.ok)]), make("span", "", l.text));
    return li;
  }));
}

function sunChanges(days) {
  const box = $("sunChanges");
  box.replaceChildren();
  if (!days.length) return;
  box.append(make("div", "sun-label", "What changed in ProPresenter, last 7 days"));
  for (const d of days) {
    box.append(make("div", "sun-day", d.day));
    for (const e of d.items) {
      const row = make("div");
      row.append(make("span", "sun-kind sun-k-" + e.kind, e.label), make("b", "", e.name));
      if (e.old) row.append(make("span", "sun-old", ` (was ${e.old})`));
      row.append(make("span", "sun-when", ` · ${e.folder}, ${e.when}`));
      box.append(row);
    }
  }
}

function showSunday(w) {
  const s = w.sunday || { state: "off" }, on = s.state !== "off";
  $("autoIntro").hidden = on;
  $("sunday").hidden = !on;
  $("sunday").closest(".way").classList.toggle("watching", on);
  // While watching, the check fills the start screen and renaming by hand is a button up top.
  document.body.classList.toggle("sun-on", on);
  $("renameNow").hidden = !on || $("empty").hidden;
  if (!on) return;
  $("sunday").dataset.state = s.state;
  $("sunBadge").replaceChildren(sunIcon(s.state));
  $("sunHead").textContent = s.headline;
  $("sunSince").textContent = "";
  $("sunBanner").hidden = !s.banner;
  $("sunBanner").textContent = s.banner || "";
  // One line each, read at a glance: a coloured icon, the folder, a word or two. The sentences
  // (what it's doing now, which folder ProPresenter links) only show under Details.
  $("sunRows").replaceChildren(...s.rows.map(sunRow));
  sunCheck(s.check);
  sunChanges(s.changes || []);
}
