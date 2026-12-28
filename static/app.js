/* FOOTBALL IQ — واجهة المحادثة والتحليلات */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const pct = (x) => (x == null ? "—" : Math.round(x * 100) + "%");
const ltr = (s) => `<span class="ltr">${esc(s)}</span>`;
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const state = { conversationId: null, day: "today", league: null, meta: null };

async function api(path, opts) {
  const res = await fetch(path, Object.assign({ headers: { "Content-Type": "application/json" } }, opts || {}));
  if (!res.ok) {
    let msg = res.status + "";
    try { const j = await res.json(); msg = j.detail || msg; } catch (e) {}
    throw new Error(msg);
  }
  return res.json();
}

/* ---------------- الهيدر والبيانات ---------------- */
async function loadMeta() {
  try {
    state.meta = await api("/api/meta");
    const d = state.meta.data;
    const pill = $("#dataPill");
    const last = d.latest_result_date || "—";
    pill.innerHTML = `<span class="dot"></span> آخر نتيجة مسجّلة: <span class="ltr">${last}</span> · ${d.matches} مباراة`;
    pill.classList.toggle("warn", !d.latest_result_date);
    $("#sidebarFoot").innerHTML =
      `المصدر: football-data.co.uk + openfootball<br>` +
      `آخر تحديث بيانات: ${(d.last_download || d.last_ingest || "—").slice(0, 16).replace("T", " ")}<br>` +
      `${d.leagues} دوريات · ${d.teams} فريق`;
  } catch (e) { console.error(e); }
}

/* ---------------- رسم التقرير ---------------- */
function reportHTML(rep) {
  const m = rep.match || {};
  const p = rep.prediction || {};
  const home = (m.home && (m.home.name_ar || m.home.name)) || "?";
  const away = (m.away && (m.away.name_ar || m.away.name)) || "?";
  const head = `
    <div class="report-head">
      <div>
        <div class="report-teams">${esc(home)} <span class="vs">VS</span> ${esc(away)}</div>
        <div class="report-meta">${esc(m.league || "")}${m.date ? " · " + ltr(m.date) : ""}${m.kickoff ? " · " + ltr(m.kickoff) : ""}${m.score ? " · النتيجة " + esc(m.score) : ""}${m.hypothetical ? " · تحليل افتراضي" : ""}</div>
      </div>
      ${p.available ? `<span class="badge ${p.confidence >= 65 ? "high" : p.confidence >= 40 ? "mid" : "low"}">الثقة ${p.confidence}/100 · ${esc(p.confidence_label)}</span>` : `<span class="badge low">بيانات غير كافية</span>`}
    </div>`;

  if (!p.available) {
    return `<div class="report">${head}<div class="warn" style="margin-top:14px">${esc(p.reason || "مفيش بيانات كافية.")}</div>
      ${rep.note ? `<div class="report-foot">${esc(rep.note)}</div>` : ""}</div>`;
  }

  const ox = p.one_x_two;
  const bars = `
    <div class="prob">
      <div class="prob-row"><span>${esc(home)}</span><span class="prob-track"><span class="prob-fill" style="width:${ox.home * 100}%"></span></span><span class="prob-val">${pct(ox.home)}</span></div>
      <div class="prob-row"><span>تعادل</span><span class="prob-track"><span class="prob-fill draw" style="width:${ox.draw * 100}%"></span></span><span class="prob-val">${pct(ox.draw)}</span></div>
      <div class="prob-row"><span>${esc(away)}</span><span class="prob-track"><span class="prob-fill" style="width:${ox.away * 100}%"></span></span><span class="prob-val">${pct(ox.away)}</span></div>
    </div>`;

  const chips = `
    <div class="chips">
      ${(p.top_scores || []).slice(0, 3).map((s) => `<span class="chip">نتيجة <b>${esc(s.score)}</b> · ${pct(s.prob)}</span>`).join("")}
      <span class="chip">أهداف متوقعة <b class="ltr">${p.expected_goals.home} - ${p.expected_goals.away}</b></span>
    </div>`;

  const markets = `
    <div class="market-grid">
      <div class="market"><div class="k">أكثر من 2.5 هدف</div><div class="v">${pct(p.over["2.5"])}</div></div>
      <div class="market"><div class="k">الفريقان يسجلان</div><div class="v">${pct(p.btts)}</div></div>
      <div class="market"><div class="k">الشوط الأول &gt; 0.5</div><div class="v">${pct(p.first_half.over_0_5)}</div></div>
      <div class="market"><div class="k">${esc(home)} يسجل</div><div class="v">${pct(p.team_goals.home_over_0_5)}</div></div>
      <div class="market"><div class="k">${esc(away)} يسجل</div><div class="v">${pct(p.team_goals.away_over_0_5)}</div></div>
      ${p.corners ? `<div class="market"><div class="k">ركنيات متوقعة</div><div class="v">${p.corners.expected} <small>أكثر من 9.5: ${pct(p.corners.over["9.5"])}</small></div></div>` : `<div class="market"><div class="k">الركنيات</div><div class="v" style="font-size:13px;color:#f8d68a">غير متاح</div></div>`}
      ${p.cards ? `<div class="market"><div class="k">كروت متوقعة</div><div class="v">${p.cards.expected} <small>أكثر من 3.5: ${pct(p.cards.over["3.5"])}</small></div></div>` : `<div class="market"><div class="k">الكروت</div><div class="v" style="font-size:13px;color:#f8d68a">غير متاح</div></div>`}
    </div>`;

  const reasons = `
    <div class="reasons">
      <h4>ليه النموذج وصل للأرقام دي</h4>
      <ul>${(p.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
      ${(p.warnings || []).map((w) => `<div class="warn">⚠️ ${esc(w)}</div>`).join("")}
    </div>`;

  const foot = `
    <div class="report-foot">
      <b>البيانات المستخدمة:</b> ${p.data_used.home_matches} مباراة للفريق الأول و${p.data_used.away_matches} للثاني · ${p.data_used.xg_used ? "xG متاح" : "xG غير متاح"} · النافذة: ${esc(p.data_used.window)}<br>
      <b>غير متاح:</b> ${esc((p.unavailable_markets || []).join(" · "))}<br>
      ${esc(rep.disclaimer || "")}${rep.note ? "<br>" + esc(rep.note) : ""}
    </div>`;

  return `<div class="report">${head}${bars}${chips}${markets}${reasons}${foot}</div>`;
}

/* ---------------- المحادثة ---------------- */
function addMessage(role, text, payload) {
  const wrap = document.createElement("div");
  wrap.className = "msg " + (role === "user" ? "user" : "bot");
  const avatar = role === "user" ? "🧑" : "⚽";
  let body = "";
  if (payload && payload.type === "analysis") body = reportHTML(payload.report);
  else if (payload && payload.type === "matches") body = matchesGridHTML(payload.matches, true);
  else if (payload && payload.type === "standings") body = standingsTableHTML(payload.rows, payload.league);
  else if (payload && payload.type === "accuracy") body = accuracyHTML(payload.summary);
  else if (payload && payload.type === "form") body = formHTML(payload.profile, payload.team);
  else body = `<div class="bubble">${esc(text)}</div>`;
  wrap.innerHTML = `<div class="avatar">${avatar}</div><div style="min-width:0">${body}</div>`;
  $("#messages").appendChild(wrap);
  wrap.scrollIntoView({ behavior: "smooth", block: "end" });
}

async function send(text) {
  text = (text || $("#input").value).trim();
  if (!text) return;
  $("#hero") && $("#hero").classList.add("hidden");
  $("#input").value = "";
  $("#sendBtn").disabled = true;
  addMessage("user", text);
  const thinking = document.createElement("div");
  thinking.className = "msg bot";
  thinking.innerHTML = `<div class="avatar">⚽</div><div class="bubble">بجمع الأرقام وأحسب…</div>`;
  $("#messages").appendChild(thinking);
  thinking.scrollIntoView({ behavior: "smooth", block: "end" });
  try {
    const res = await api("/api/chat", { method: "POST", body: JSON.stringify({ message: text, conversation_id: state.conversationId }) });
    state.conversationId = res.conversation_id;
    thinking.remove();
    addMessage("bot", res.reply, res.payload);
    loadConversations();
  } catch (e) {
    thinking.remove();
    addMessage("bot", "حصل خطأ: " + e.message);
  } finally {
    $("#sendBtn").disabled = false;
    $("#input").focus();
  }
}

async function loadConversations() {
  try {
    const { conversations } = await api("/api/conversations");
    $("#conversations").innerHTML = conversations.slice(0, 30).map((c) =>
      `<a class="conv" href="#/chat" data-conv="${c.id}">${esc(c.title)}</a>`).join("") || `<div class="conv">لسه مفيش محادثات</div>`;
    $$("#conversations .conv[data-conv]").forEach((el) => el.onclick = () => openConversation(Number(el.dataset.conv)));
  } catch (e) { console.error(e); }
}

async function openConversation(id) {
  const data = await api("/api/conversations/" + id);
  state.conversationId = id;
  $("#messages").innerHTML = "";
  $("#hero") && $("#hero").classList.add("hidden");
  data.messages.forEach((m) => addMessage(m.role === "user" ? "user" : "bot", m.content, m.payload));
  location.hash = "#/chat";
}

function newChat() {
  state.conversationId = null;
  $("#messages").innerHTML = "";
  $("#hero") && $("#hero").classList.remove("hidden");
  $("#input").focus();
  location.hash = "#/chat";
}

/* ---------------- كروت المباريات ---------------- */
function cardHTML(c) {
  const p = c.prediction;
  const meta = `${esc(c.league || "")}${c.kickoff ? " · " + esc(c.kickoff) : ""}`;
  if (!p) {
    return `<div class="card na" data-id="${c.id}">
      <div class="card-top"><span>${meta}</span><span class="ltr">${esc(c.date)}</span></div>
      <div class="card-teams"><span>${esc(c.home)}</span><span class="mid">VS</span><span>${esc(c.away)}</span></div>
      <div class="card-foot"><span style="color:#f8d68a">بيانات غير كافية</span><span></span></div>
      <div class="card-foot"><span style="font-size:11px">${esc((c.reason || "").slice(0, 70))}</span></div>
    </div>`;
  }
  return `<div class="card" data-id="${c.id}">
    <div class="card-top"><span>${meta}</span><span class="ltr">${esc(c.date)}</span></div>
    <div class="card-teams"><span>${esc(c.home)}</span><span class="mid">VS</span><span>${esc(c.away)}</span></div>
    <div class="mini-bars">
      <i class="h" style="width:${p.home * 100}%"></i><i class="d" style="width:${p.draw * 100}%"></i><i class="a" style="width:${p.away * 100}%"></i>
    </div>
    <div class="card-foot">
      <span>${pct(p.home)} · ${pct(p.draw)} · ${pct(p.away)}</span>
      <span class="badge ${p.confidence >= 65 ? "high" : p.confidence >= 40 ? "mid" : "low"}">ثقة ${p.confidence}</span>
    </div>
    <div class="card-foot"><span>النتيجة الأرجح ${esc(p.score)}</span><span>أهداف متوقعة ${p.total_goals}</span></div>
  </div>`;
}

function matchesGridHTML(matches, compact) {
  if (!matches || !matches.length) return `<div class="empty">مفيش مباريات في اليوم ده في الدوريات المغطاة.</div>`;
  return `<div class="cards" style="margin-top:10px">${matches.map(cardHTML).join("")}</div>`;
}

function standingsTableHTML(rows, league) {
  if (!rows || !rows.length) return `<div class="empty">مفيش ترتيب متاح.</div>`;
  return `<div class="table-wrap" style="margin-top:12px"><table>
    <thead><tr><th>#</th><th>الفريق</th><th>لعب</th><th>ف</th><th>ت</th><th>خ</th><th>له</th><th>عليه</th><th>+/-</th><th>نقاط</th></tr></thead>
    <tbody>${rows.map((r) => `<tr>
      <td><span class="pos">${r.position}</span></td>
      <td><a href="#/team/${r.team_id}">${esc(r.name_ar || r.name)}</a></td>
      <td>${r.played}</td><td>${r.won}</td><td>${r.drawn}</td><td>${r.lost}</td>
      <td>${r.gf}</td><td>${r.ga}</td><td>${r.gd > 0 ? "+" : ""}${r.gd}</td><td><b>${r.points}</b></td></tr>`).join("")}
    </tbody></table></div>`;
}

function formHTML(prof, team) {
  if (!prof) return `<div class="empty">مفيش بيانات.</div>`;
  return `<div class="report">
    <div class="report-head"><div><div class="report-teams">${esc(team.name)}</div>
      <div class="report-meta">فورمة آخر 5: ${esc(prof.form || "—")} · ${prof.matches} مباراة مسجّلة · Elo ${prof.elo}</div></div>
      <span class="badge mid">تحليل فورم</span></div>
    <div class="market-grid">
      <div class="market"><div class="k">أهداف مسجلة/مباراة</div><div class="v">${prof.gf != null ? prof.gf.toFixed(2) : "—"}</div></div>
      <div class="market"><div class="k">أهداف مستقبلة/مباراة</div><div class="v">${prof.ga != null ? prof.ga.toFixed(2) : "—"}</div></div>
      <div class="market"><div class="k">xG لصالحه</div><div class="v">${prof.xgf != null ? prof.xgf.toFixed(2) : "غير متاح"}</div></div>
      <div class="market"><div class="k">xG ضده</div><div class="v">${prof.xga != null ? prof.xga.toFixed(2) : "غير متاح"}</div></div>
      <div class="market"><div class="k">ركنيات لصالحه</div><div class="v">${prof.corners_for ? prof.corners_for.toFixed(1) : "غير متاح"}</div></div>
      <div class="market"><div class="k">كروت/مباراة</div><div class="v">${prof.cards_for ? prof.cards_for.toFixed(1) : "غير متاح"}</div></div>
    </div>
    <div class="reasons"><h4>آخر النتائج</h4><ul>
      ${(prof.last || []).map((m) => `<li>${esc(m.date)} — ${esc(m.score)} مع ${esc(m.opponent_ar || m.opponent)} (${m.venue === "home" ? "أرضه" : "خارج أرضه"})</li>`).join("")}
    </ul></div></div>`;
}

function accuracyHTML(s) {
  if (!s) return `<div class="empty">مفيش بيانات.</div>`;
  return `<div class="stat-grid">
    <div class="stat"><div class="k">توقعات مسوّاة</div><div class="v">${s.settled}</div></div>
    <div class="stat"><div class="k">الصحيحة</div><div class="v">${s.correct}</div></div>
    <div class="stat"><div class="k">نسبة الدقة</div><div class="v">${s.accuracy != null ? pct(s.accuracy) : "—"}</div></div>
    <div class="stat"><div class="k">Brier (أقل أفضل)</div><div class="v">${s.avg_brier != null ? s.avg_brier : "—"} <small>مرجع 0.667</small></div></div>
    <div class="stat"><div class="k">Log Loss</div><div class="v">${s.avg_log_loss != null ? s.avg_log_loss : "—"}</div></div>
    <div class="stat"><div class="k">قيد الانتظار</div><div class="v">${s.pending}</div></div>
  </div>`;
}

/* ---------------- الصفحات ---------------- */
async function loadToday(day) {
  state.day = day || state.day;
  const data = await api(`/api/matches?day=${state.day}`);
  $("#todayCards").innerHTML = matchesGridHTML(data.matches);
  bindCards();
  renderLeagueFilters("#todayFilters", data.matches, async (code) => {
    const d2 = await api(`/api/matches?day=${state.day}${code ? "&league=" + code : ""}`);
    $("#todayCards").innerHTML = matchesGridHTML(d2.matches);
    bindCards();
  });
}

async function loadPredictions(day) {
  state.day = day || state.day;
  const data = await api(`/api/predictions?day=${state.day}`);
  $("#predCards").innerHTML = matchesGridHTML(data.matches);
  bindCards();
  renderLeagueFilters("#predCardsFilters", data.matches, async (code) => {
    const d2 = await api(`/api/predictions?day=${state.day}${code ? "&league=" + code : ""}`);
    $("#predCards").innerHTML = matchesGridHTML(d2.matches);
    bindCards();
  });
}

function renderLeagueFilters(sel, matches, cb) {
  const box = $(sel);
  if (!box) return;
  const leagues = [...new Set(matches.map((m) => m.league_code))].filter(Boolean);
  box.innerHTML = `<button class="active" data-code="">الكل</button>` +
    leagues.map((c) => `<button data-code="${c}">${esc((matches.find((m) => m.league_code === c) || {}).league || c)}</button>`).join("");
  $$("button", box).forEach((b) => b.onclick = () => {
    $$("button", box).forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    cb(b.dataset.code || null);
  });
}

function bindCards() {
  $$(".card").forEach((el) => el.onclick = () => {
    if (el.classList.contains("na")) return;
    location.hash = "#/chat";
    send("حلل مباراة رقم " + el.dataset.id);
  });
}

async function loadLeagues() {
  const { leagues } = await api("/api/leagues");
  $("#leagueGrid").innerHTML = leagues.map((l) => `
    <div class="league-card" data-code="${l.code}">
      <div class="name">${esc(l.name_ar)}</div>
      <div class="meta">${esc(l.country_ar || "")} · ${l.played} مباراة مسجّلة من ${l.matches}</div>
    </div>`).join("");
  $$(".league-card").forEach((el) => el.onclick = () => loadStandings(el.dataset.code));
  if (leagues.length) loadStandings(leagues[0].code);
}

async function loadStandings(code) {
  const data = await api(`/api/leagues/${code}/standings`);
  $("#standingsBox").innerHTML = `<h3 class="sub">${esc(data.league.name_ar)} — موسم ${esc(data.season)}</h3>` +
    standingsTableHTML(data.standings) +
    `<h3 class="sub">آخر المباريات</h3><div class="table-wrap"><table>
      <thead><tr><th>التاريخ</th><th>المباراة</th><th>النتيجة</th></tr></thead><tbody>
      ${data.recent_matches.map((m) => `<tr><td>${esc(m.match_date)}</td>
        <td>${esc(m.home_ar || m.home)} × ${esc(m.away_ar || m.away)}</td>
        <td>${m.status === "finished" ? m.home_goals + " - " + m.away_goals : "لسه"}</td></tr>`).join("")}
      </tbody></table></div>`;
}

async function loadMy() {
  const { conversations } = await api("/api/conversations");
  $("#myList").innerHTML = conversations.map((c) => `
    <div class="list-item"><a href="#/chat" data-conv="${c.id}">${esc(c.title)}</a>
      <span class="when">${esc(c.updated_at.slice(0, 16).replace("T", " "))} · ${c.messages} رسالة</span></div>`).join("")
    || `<div class="empty">لسه مفيش تحليلات محفوظة.</div>`;
  $$("#myList [data-conv]").forEach((el) => el.onclick = (e) => { e.preventDefault(); openConversation(Number(el.dataset.conv)); });
}

async function loadAccuracy() {
  const s = await api("/api/accuracy");
  $("#accStats").innerHTML = accuracyHTML(s).replace(/^<div class="stat-grid">|<\/div>$/g, "");
  const bt = s.backtest;
  $("#accBacktest").innerHTML = !bt || !bt.evaluated ? "" : `
    <h3 class="sub">اختبار رجعي على مباريات لعبت (walk-forward)</h3>
    <p class="muted">${esc(bt.note)}</p>
    <div class="stat-grid">
      <div class="stat"><div class="k">مباريات مُختبرة</div><div class="v">${bt.evaluated}</div></div>
      <div class="stat"><div class="k">نسبة الدقة</div><div class="v">${pct(bt.accuracy)}</div></div>
      <div class="stat"><div class="k">Brier (أقل أفضل)</div><div class="v">${bt.avg_brier} <small>مرجع 0.667</small></div></div>
      <div class="stat"><div class="k">Log Loss</div><div class="v">${bt.avg_log_loss}</div></div>
    </div>
    <div class="table-wrap"><table>
      <thead><tr><th>شريحة الثقة</th><th>عدد</th><th>صحيحة</th><th>نسبة</th><th>Brier</th></tr></thead>
      <tbody>${bt.by_confidence.map((r) => `<tr><td>${esc(r.band)}</td><td>${r.n}</td><td>${r.correct || 0}</td>
        <td>${r.n ? pct((r.correct || 0) / r.n) : "—"}</td><td>${r.brier}</td></tr>`).join("")}</tbody>
    </table></div>`;
  $("#accLeagues").innerHTML = (s.by_league && s.by_league.length) ? `<h3 class="sub">حسب الدوري</h3><div class="table-wrap"><table>
    <thead><tr><th>الدوري</th><th>مسوّاة</th><th>صحيحة</th><th>Brier</th><th>Log Loss</th></tr></thead><tbody>
    ${s.by_league.map((r) => `<tr><td>${esc(r.name_ar)}</td><td>${r.n}</td><td>${r.correct || 0}</td><td>${r.brier}</td><td>${r.log_loss}</td></tr>`).join("")}
    </tbody></table></div>` : "";
  $("#accTable").innerHTML = `<thead><tr><th>التاريخ</th><th>المباراة</th><th>التوقع</th><th>النتيجة</th><th>صح؟</th><th>Brier</th><th>الثقة</th></tr></thead><tbody>
    ${(s.recent || []).map((r) => `<tr><td>${esc(r.match_date)}</td><td>${esc(r.home)} × ${esc(r.away)}</td>
      <td>${esc(r.pick)}</td><td>${r.home_goals} - ${r.away_goals}</td>
      <td>${r.correct ? "✅" : "❌"}</td><td>${r.brier}</td><td>${r.confidence}</td></tr>`).join("") ||
      `<tr><td colspan="7" style="text-align:center;color:#8b9ab8">مفيش توقعات مسوّاة لحد الآن — التوقعات بتتقفل قبل المباراة وبتتقيّم بعد النتيجة.</td></tr>`}
    </tbody>`;
}

async function loadAdmin() {
  const s = await api("/api/admin/stats");
  const c = s.counts;
  $("#adminCounts").innerHTML = [
    ["مباريات", c.matches], ["منتهية", c.finished], ["قادمة", c.scheduled], ["فرق", c.teams],
    ["محادثات", c.conversations], ["رسائل", c.messages], ["توقعات", c.predictions], ["مسوّاة", c.settled],
  ].map(([k, v]) => `<div class="stat"><div class="k">${k}</div><div class="v">${v}</div></div>`).join("");
  $("#providersTable").innerHTML = `<thead><tr><th>المزوّد</th><th>الحالة</th><th>مفتاح</th><th>سقف</th><th>طلبات النهاردة</th></tr></thead><tbody>
    ${s.providers.map((p) => `<tr><td>${esc(p.name)}</td><td>${esc(p.status)}</td><td>${p.needs_key ? (p.configured ? "موجود" : "ناقص") : "مش مطلوب"}</td>
      <td style="white-space:normal;max-width:280px">${esc(p.cap)}</td><td>${p.requests_today}</td></tr>`).join("")}</tbody>`;
  $("#usageTable").innerHTML = `<thead><tr><th>المزوّد</th><th>طلبات</th><th>ناجحة</th><th>آخر طلب</th></tr></thead><tbody>
    ${(s.usage_by_provider || []).map((u) => `<tr><td>${esc(u.provider)}</td><td>${u.calls}</td><td>${u.ok_calls || 0}</td><td>${esc((u.last_call || "").slice(0, 19).replace("T", " "))}</td></tr>`).join("") ||
      `<tr><td colspan="4" style="text-align:center;color:#8b9ab8">مفيش استهلاك مسجّل (المصادر الحالية ملفات بدون مفتاح).</td></tr>`}</tbody>`;
  $("#errorsTable").innerHTML = `<thead><tr><th>الوقت</th><th>المكان</th><th>الخطأ</th></tr></thead><tbody>
    ${(s.errors || []).map((e) => `<tr><td>${esc((e.ts || "").slice(0, 19).replace("T", " "))}</td><td>${esc(e.where_at || "")}</td><td style="white-space:normal">${esc(e.message || "")}</td></tr>`).join("") ||
      `<tr><td colspan="3" style="text-align:center;color:#8b9ab8">مفيش أخطاء مسجّلة.</td></tr>`}</tbody>`;
}

/* ---------------- الراوتر ---------------- */
const TITLES = { chat: "المحادثة الذكية", today: "مباريات اليوم", predictions: "مركز التوقعات", leagues: "الدوريات", team: "تحليل فريق", my: "تحليلاتي", accuracy: "مركز الدقة", admin: "الإدارة" };

async function loadTeam(id) {
  const box = $("#teamBox");
  box.innerHTML = `<div class="empty">جاري التحميل…</div>`;
  try {
    const d = await api("/api/teams/" + id);
    const t = d.team, p = d.profile;
    $("#teamTitle").textContent = t.name_ar || t.name;
    const st = (k, v, sub) => `<div class="stat"><div class="k">${k}</div><div class="v">${v}${sub ? ` <small>${sub}</small>` : ""}</div></div>`;
    box.innerHTML = `
      <div class="stat-grid">
        ${st("مباريات مسجّلة", p ? p.matches : 0)}
        ${st("فورمة آخر 5", p && p.form ? `<span class="ltr">${p.form}</span>` : "—")}
        ${st("أهداف مسجلة/مباراة", p && p.gf != null ? p.gf.toFixed(2) : "—")}
        ${st("أهداف مستقبلة/مباراة", p && p.ga != null ? p.ga.toFixed(2) : "—")}
        ${st("xG لصالحه", p && p.xgf != null ? p.xgf.toFixed(2) : "غير متاح")}
        ${st("xG ضده", p && p.xga != null ? p.xga.toFixed(2) : "غير متاح")}
        ${st("ركنيات لصالحه", p && p.corners_for ? p.corners_for.toFixed(1) : "غير متاح")}
        ${st("كروت/مباراة", p && p.cards_for ? p.cards_for.toFixed(1) : "غير متاح")}
        ${st("تقييم Elo", p ? p.elo : "—")}
        ${d.table_row ? st("الترتيب الحالي", d.table_row.position, `${d.table_row.points} نقطة`) : ""}
      </div>
      <h3 class="sub">آخر المباريات</h3>
      <div class="table-wrap"><table><thead><tr><th>التاريخ</th><th>الخصم</th><th>الملعب</th><th>النتيجة</th><th>الحصيلة</th></tr></thead><tbody>
        ${(p && p.last || []).map((m) => `<tr><td class="ltr">${esc(m.date)}</td><td>${esc(m.opponent_ar || m.opponent)}</td>
          <td>${m.venue === "home" ? "أرضه" : "خارج أرضه"}</td><td>${esc(m.score)}</td>
          <td>${m.result === "W" ? "فوز" : m.result === "D" ? "تعادل" : "خسارة"}</td></tr>`).join("") || `<tr><td colspan="5" style="text-align:center;color:#8b9ab8">مفيش مباريات مسجّلة.</td></tr>`}
      </tbody></table></div>
      <h3 class="sub">المباريات القادمة</h3>
      <div class="table-wrap"><table><thead><tr><th>التاريخ</th><th>المباراة</th><th>البطولة</th><th></th></tr></thead><tbody>
        ${(d.upcoming || []).map((m) => `<tr><td class="ltr">${esc(m.match_date)}</td>
          <td>${esc(m.home_ar || m.home)} × ${esc(m.away_ar || m.away)}</td><td>${esc(m.league_ar || "")}</td>
          <td><button class="btn ghost" onclick="window.__analyze(${m.id})">حلّلها</button></td></tr>`).join("") || `<tr><td colspan="4" style="text-align:center;color:#8b9ab8">مفيش مباريات قادمة مسجّلة.</td></tr>`}
      </tbody></table></div>`;
  } catch (e) {
    box.innerHTML = `<div class="empty">مش لاقي الفريق: ${esc(e.message)}</div>`;
  }
}

window.__analyze = (id) => { location.hash = "#/chat"; send("حلل مباراة رقم " + id); };

function route() {
  const parts = (location.hash.replace("#/", "") || "chat").split("/");
  const view = parts[0];
  $$(".view").forEach((v) => v.classList.add("hidden"));
  const el = $("#view-" + view);
  (el || $("#view-chat")).classList.remove("hidden");
  $$("#nav a").forEach((a) => a.classList.toggle("active", a.dataset.view === view));
  $("#viewTitle").textContent = TITLES[view] || "FOOTBALL IQ";
  $("#sidebar").classList.remove("open");
  if (view === "today") loadToday();
  if (view === "predictions") loadPredictions();
  if (view === "leagues") loadLeagues();
  if (view === "my") loadMy();
  if (view === "accuracy") loadAccuracy();
  if (view === "admin") loadAdmin();
  if (view === "team" && parts[1]) loadTeam(parts[1]);
}

/* ---------------- الأحداث ---------------- */
$("#composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
$("#input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
});
$("#input").addEventListener("input", (e) => {
  e.target.style.height = "auto";
  e.target.style.height = Math.min(e.target.scrollHeight, 160) + "px";
});
$("#newChat").onclick = newChat;
$("#burger").onclick = () => $("#sidebar").classList.toggle("open");
$$("#suggestions button").forEach((b) => b.onclick = () => send(b.dataset.q));
$$("#todayToggle button").forEach((b) => b.onclick = () => {
  $$("#todayToggle button").forEach((x) => x.classList.remove("active"));
  b.classList.add("active"); loadToday(b.dataset.day);
});
$$("#predToggle button").forEach((b) => b.onclick = () => {
  $$("#predToggle button").forEach((x) => x.classList.remove("active"));
  b.classList.add("active"); loadPredictions(b.dataset.day);
});
$("#refreshData").onclick = async (e) => {
  e.target.disabled = true; $("#adminNote").textContent = "بيحمّل من المصادر…";
  try { const r = await api("/api/admin/refresh", { method: "POST" }); $("#adminNote").textContent = "تم التحديث: " + JSON.stringify(r.stats); loadAdmin(); loadMeta(); }
  catch (err) { $("#adminNote").textContent = "فشل: " + err.message; }
  finally { e.target.disabled = false; }
};
$("#syncProviders").onclick = async (e) => {
  e.target.disabled = true; $("#adminNote").textContent = "بيزامن…";
  try { const r = await api("/api/admin/sync-providers", { method: "POST" }); $("#adminNote").textContent = JSON.stringify(r); }
  catch (err) { $("#adminNote").textContent = "فشل: " + err.message; }
  finally { e.target.disabled = false; }
};
$("#lockPreds").onclick = async (e) => {
  e.target.disabled = true;
  try { const r = await api("/api/predictions/lock", { method: "POST", body: JSON.stringify({ days_ahead: 7 }) }); $("#adminNote").textContent = "اتثبّت " + r.locked + " توقع."; }
  catch (err) { $("#adminNote").textContent = "فشل: " + err.message; }
  finally { e.target.disabled = false; }
};
$("#settlePreds").onclick = async (e) => {
  e.target.disabled = true;
  try { const r = await api("/api/predictions/settle", { method: "POST" }); $("#adminNote").textContent = "اتسوّى " + r.settled + " توقع."; }
  catch (err) { $("#adminNote").textContent = "فشل: " + err.message; }
  finally { e.target.disabled = false; }
};
window.addEventListener("hashchange", route);

/* ---------------- بدء التشغيل ---------------- */
loadMeta();
loadConversations();
route();

/* ---------------- PWA: تسجيل الـservice worker (بدون كاش) ---------------- */
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/service-worker.js").catch(() => {});
  });
}
