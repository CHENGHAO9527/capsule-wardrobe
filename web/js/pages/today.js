const $ = s => document.querySelector(s);
let meta = null;
let data = null;
let idx = 0;          // 当前看的是第几套
let busy = false;

// 当日天气。拿到了就自动填温度 —— 这一屏的默认值不该是"20℃"这个凭空数字。
let wx = null;
let wxAuto = true;        // 用户手动调过就变 false，表示"今天我自己定"
let wxHits = [];          // 上一次城市搜索的结果
let visionOn = false;     // 视觉模型是否已经接上（#visionCta 的显示条件用）
let commuteMode = 'ebike'; // 通勤方式：ebike=电瓶车抗风 / bike=自行车三层 / drive=开车常规
const URL_HAS_TEMP = new URLSearchParams(location.search).has('temp');

function normCommute(v) {
  if (v === 'ride') return 'ebike';
  return (v === 'ebike' || v === 'bike' || v === 'drive') ? v : 'ebike';
}

const LS_KEY = 'capsule.env';
const TODAY_CACHE_KEY = 'capsule.today_cache.v1';
const TODAY_CACHE_TTL = 30 * 60 * 1000;
const T_MIN = -8, T_MAX = 36;   // 和后面几页保持一致

function localTodayIso() {
  const d = new Date();
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function readTodayCache() {
  try {
    const raw = localStorage.getItem(TODAY_CACHE_KEY);
    if (!raw) return null;
    const c = JSON.parse(raw);
    if (!c || !c.data) return null;
    if (c.day !== localTodayIso()) return null;
    if (c.rev !== getClosetRev()) return null;
    if ((Date.now() - Number(c.savedAt || 0)) > TODAY_CACHE_TTL) return null;
    return c;
  } catch (e) {
    return null;
  }
}

function writeTodayCache() {
  try {
    if (!data || curDate || ($('#anchor') && $('#anchor').value)) return;
    localStorage.setItem(TODAY_CACHE_KEY, JSON.stringify({
      day: localTodayIso(),
      rev: getClosetRev(),
      temp: Number($('#temp').value),
      occ: $('#occ').value || '',
      commute: commuteMode,
      wxAuto,
      wx,
      data,
      tlData,
      idx,
      savedAt: Date.now(),
    }));
  } catch (e) {}
}

function clearTodayCache() {
  try { localStorage.removeItem(TODAY_CACHE_KEY); } catch (e) {}
}

function env() {
  let t = 20, o = '';
  try {
    const v = JSON.parse(localStorage.getItem(LS_KEY) || '{}');
    if (typeof v.temp === 'number') t = v.temp;
    if (typeof v.occ === 'string') o = v.occ;
  } catch (e) {}
  // 允许用 ?temp=23&occ=通勤 直接定位（方便收藏、也方便排查）
  const q = new URLSearchParams(location.search);
  const qt = Number(q.get('temp'));
  if (q.has('temp') && Number.isFinite(qt) && qt >= -10 && qt <= 40) t = qt;
  if (q.has('occ')) o = q.get('occ') || '';
  return { temp: t, occ: o };
}
function saveEnv(t, o) {
  try { localStorage.setItem(LS_KEY, JSON.stringify({ temp: t, occ: o })); } catch (e) {}
}

function bindEvents() {
  $('#occ').addEventListener('change', () => {
    saveEnv(Number($('#temp').value), $('#occ').value);
    fetchToday({ reroll: true });
    // 场合变了，"那天能不能穿"的答案也跟着变，时间轴必须重算。
    loadTimeline();
  });

  $('#tuneBtn').addEventListener('click', () => togglePanel());

  const pickBtn = $('#anchorPickBtn');
  if (pickBtn) pickBtn.addEventListener('click', () => openAnchorSheet());

  const sheet = $('#anchorsheet');
  if (sheet) {
    sheet.addEventListener('click', async (e) => {
      if (e.target.closest('[data-anchor-close]') || e.target.classList.contains('mask')) {
        closeAnchorSheet();
        return;
      }
      const tab = e.target.closest('[data-anchor-tab]');
      if (tab) {
        anchorSlotFilter = tab.dataset.anchorTab || 'ALL';
        renderAnchorSheet();
        return;
      }
      const pick = e.target.closest('[data-anchor-pick]');
      if (pick) {
        await selectAnchor(pick.dataset.anchorPick || '');
      }
    });
  }

  if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
    document.addEventListener('keydown', (e) => {
      const sh = $('#anchorsheet');
      if (e.key === 'Escape' && sh && !sh.hidden) closeAnchorSheet();
    });
  }

  $('#tminus').addEventListener('click', () => nudgeTemp(-1));
  $('#tplus').addEventListener('click', () => nudgeTemp(1));

  const cseg = $('#commuteSeg');
  if (cseg) {
    cseg.addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-commute]');
      if (!btn) return;
      const next = normCommute(btn.dataset.commute);
      if (next === commuteMode) return;
      commuteMode = next;
      paintCommute();
      clearTodayCache();
      try {
        await API.post('/api/prefs', { commute: commuteMode });
      } catch (err) {
        toast('切换失败：' + (err && err.message ? err.message : err));
        return;
      }
      await fetchToday({ reroll: false });
      loadTimeline();
    });
  }
}

function paintCommute() {
  const cseg = $('#commuteSeg');
  if (!cseg || typeof cseg.querySelectorAll !== 'function') return;
  cseg.querySelectorAll('[data-commute]').forEach(b => {
    if (b.classList) b.classList.toggle('on', b.dataset.commute === commuteMode);
  });
}

async function boot() {
  const e0 = env();
  $('#temp').value = e0.temp;
  paintTemp();
  paintCommute();
  $('#envnote').innerHTML = '<a href="/plan">排一周 / 旅行 ›</a>　·　<a href="/wardrobe#store">换季放入衣橱 ›</a>';
  bindEvents();
  togglePanel(false);        // 显式收起：不要依赖 HTML 上的 hidden 属性跟 JS 状态一致

  const cached = !URL_HAS_TEMP ? readTodayCache() : null;
  if (cached) {
    wx = cached.wx || null;
    wxAuto = cached.wxAuto !== undefined ? !!cached.wxAuto : true;
    data = cached.data;
    tlData = cached.tlData || null;
    idx = Number(cached.idx) || 0;
    if (cached.commute) commuteMode = normCommute(cached.commute);
    else if (data && data.commute) commuteMode = normCommute(data.commute);
    if (cached.temp != null) $('#temp').value = cached.temp;
    const occVal = cached.occ || '';
    $('#occ').innerHTML = '<option value="">不限</option>'
      + (occVal ? `<option value="${esc(occVal)}">${esc(occVal)}</option>` : '');
    $('#occ').value = occVal;
    paintTemp();
    paintCommute();
    paintWx();
    render();
    if (tlData && tlData.ok && (tlData.days || []).length) {
      $('#timeline').hidden = false;
      renderTimeline();
    }
    loadMeta().then(m => {
      meta = m;
      const cur = $('#occ').value || occVal;
      $('#occ').innerHTML = '<option value="">不限</option>' + option(meta.occasions, cur);
      $('#occ').value = cur;
    }).catch(() => {});
    refreshVisionCta();
    return;
  }

  meta = await loadMeta();
  if (meta && meta.commute) {
    commuteMode = normCommute(meta.commute);
    paintCommute();
  }
  $('#occ').innerHTML = '<option value="">不限</option>' + option(meta.occasions, e0.occ);
  $('#occ').value = e0.occ;

  await refreshVisionCta();
  await loadWeather();                    // 必须在 fetchToday 之前：它会改温度
  await fetchToday({ reroll: false });
  // 时间轴放在最后：它是"多给一眼"的信息，主推那三套先出来。
  await loadTimeline();
}

/* ══════════ 温度：一个状态源，两个读数 ══════════
   `#temp`（hidden input）是唯一状态源；温控条上的大数字和步进器里的数字
   都只是它的**读数**。这样"到底按几度挑的衣服"永远只有一个答案。 */

function paintTemp() {
  const t = Number($('#temp').value);
  if (!Number.isFinite(t)) return;
  const txt = t + '℃';
  const a = $('#tempv'); if (a) a.textContent = txt;
  const b = $('#tempsv'); if (b) b.textContent = txt;
  const lo = $('#tminus'); if (lo) lo.disabled = t <= T_MIN;
  const hi = $('#tplus'); if (hi) hi.disabled = t >= T_MAX;
}

function togglePanel(force) {
  const p = $('#panel');
  if (!p) return;
  const open = (force === undefined) ? !!p.hidden : !!force;
  p.hidden = !open;
  const btn = $('#tuneBtn');
  if (btn) {
    btn.textContent = open ? '收起' : '调';
    if (btn.setAttribute) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  }
}

/* 「围绕某件搭」可视化选衣面板：带照片和分类筛选 */
let anchorItems = [];
let anchorLoaded = false;
let anchorLoadErr = '';
let anchorSlotFilter = 'ALL';
const ANCHOR_SLOT_ORDER = ['L1', 'L2', 'L3', 'L4I', 'L4', 'L5', 'ACC'];

async function loadAnchorItems() {
  if (anchorLoaded) return true;
  anchorLoadErr = '';
  try {
    anchorItems = (await API.get('/api/items?stage=owned')) || [];
    anchorLoaded = true;
    return true;
  } catch (e) {
    anchorLoaded = false;
    anchorLoadErr = (e && e.message) ? e.message : '加载失败';
    return false;
  }
}

function closeAnchorSheet() {
  const sh = $('#anchorsheet');
  if (sh) sh.hidden = true;
}

async function openAnchorSheet() {
  const sh = $('#anchorsheet');
  if (!sh) return;
  sh.hidden = false;
  if (!anchorLoaded) {
    sh.innerHTML = `<div class="mask" data-anchor-close="1"></div>
      <div class="sheet">
        <div class="sheettop">
          <div class="sheettitle">选一件围绕搭</div>
          <button type="button" class="btn sm" style="border-radius:var(--pill)" data-anchor-close="1">关闭</button>
        </div>
        <div class="sheetbody"><div class="empty">加载单品中 <span class="spin"></span></div></div>
      </div>`;
    await loadAnchorItems();
  }
  renderAnchorSheet();
}

function renderAnchorSheet() {
  const sh = $('#anchorsheet');
  if (!sh) return;
  const curId = String(($('#anchor') && $('#anchor').value) || '');
  if (anchorLoadErr) {
    sh.innerHTML = `<div class="mask" data-anchor-close="1"></div>
      <div class="sheet">
        <div class="sheettop">
          <div class="sheettitle">选一件围绕搭</div>
          <button type="button" class="btn sm" style="border-radius:var(--pill)" data-anchor-close="1">关闭</button>
        </div>
        <div class="sheetbody"><div class="empty">没拉到单品（${esc(anchorLoadErr)}）</div></div>
      </div>`;
    return;
  }

  const bySlot = {};
  for (const it of anchorItems) {
    if (it.status && it.status !== 'in_wardrobe') continue;
    (bySlot[it.slot] = bySlot[it.slot] || []).push(it);
  }
  const activeSlots = ANCHOR_SLOT_ORDER.filter(s => (bySlot[s] || []).length);
  if (anchorSlotFilter !== 'ALL' && !bySlot[anchorSlotFilter]) anchorSlotFilter = 'ALL';
  const showSlots = anchorSlotFilter === 'ALL' ? activeSlots : activeSlots.filter(s => s === anchorSlotFilter);

  const washedSet = new Set(((data && data.washed) || []).map(x => Number(x.id)));
  const cardHtml = it => {
    const on = String(it.id) === curId;
    const inWash = washedSet.has(Number(it.id));
    const tempTxt = (it.temp_min != null && it.temp_max != null) ? `${it.temp_min}~${it.temp_max}℃` : '';
    const subTxt = [it.category || '', tempTxt].filter(Boolean).join(' · ');
    return `<button type="button" class="anchor-item${on ? ' on' : ''}" data-anchor-pick="${it.id}">
      ${it.img_display
        ? `<img src="${esc(it.img_display)}" alt="">`
        : `<div class="ph">${esc(slotName(it.slot))}</div>`}
      <div class="an">${colorDot(it.color_hex)}${esc(it.name)}${inWash ? ' <span class="tag warn">在洗</span>' : ''}</div>
      <div class="am">${esc(subTxt)}</div>
    </button>`;
  };

  sh.innerHTML = `
    <div class="mask" data-anchor-close="1"></div>
    <div class="sheet">
      <div class="sheettop">
        <div class="sheettitle">选一件围绕搭</div>
        ${curId ? `<button type="button" class="btn sm" style="border-radius:var(--pill)" data-anchor-pick="">不限</button>` : ''}
        <button type="button" class="btn sm" style="border-radius:var(--pill)" data-anchor-close="1">关闭</button>
      </div>
      <div class="anchor-tabs">
        <button type="button" class="${anchorSlotFilter === 'ALL' ? 'on' : ''}" data-anchor-tab="ALL">全部</button>
        ${activeSlots.map(s => `<button type="button" class="${anchorSlotFilter === s ? 'on' : ''}" data-anchor-tab="${s}">${esc(slotName(s))}</button>`).join('')}
      </div>
      <div class="sheetbody">
        ${showSlots.length
          ? showSlots.map(s => `
              <div class="pgroup">
                ${anchorSlotFilter === 'ALL' ? `<div class="pgh">${esc(slotName(s))}</div>` : ''}
                <div class="anchor-grid">${bySlot[s].map(cardHtml).join('')}</div>
              </div>`).join('')
          : '<div class="empty">没有可选单品</div>'}
      </div>
    </div>`;
}

async function selectAnchor(id) {
  const val = id ? String(id) : '';
  const el = $('#anchor');
  if (el) el.value = val;
  const item = val ? anchorItems.find(x => String(x.id) === val) : null;
  const note = $('#anchornote');
  if (note) {
    note.hidden = !val;
    note.textContent = val ? `只看含「${item ? item.name : '这件'}」的搭配` : '';
  }
  const btn = $('#anchorPickBtn');
  if (btn) {
    btn.innerHTML = val
      ? `<span>围绕：${esc(item ? item.name : '已选单品')}</span><span>更换 ›</span>`
      : `<span>看图选一件</span><span>›</span>`;
  }
  closeAnchorSheet();
  await fetchToday({ reroll: false });
}

function nudgeTemp(d) { setTemp(Number($('#temp').value) + d); }

/* 调温：按下即重算（不是松手才算）。手动调过就标记 wxAuto=false ——
   之后天气刷新不再覆盖用户自己的选择。 */
function setTemp(t) {
  const v = Math.min(T_MAX, Math.max(T_MIN, Number(t)));
  if (!Number.isFinite(v)) return;
  $('#temp').value = v;
  wxAuto = false;
  paintTemp();
  paintWx();
  saveEnv(v, $('#occ').value);
  fetchToday({ reroll: true });
}

function applyTemp(t) {
  if (t == null) return;
  $('#temp').value = t;
  paintTemp();
}

/* ══════════ 当日天气 ══════════
   天气是增强，不是必经环节：拉不到就安静地留一个步进器，
   绝不能让首页打不开，也绝不编一个温度顶上。 */

async function loadWeather() {
  try {
    wx = await API.get('/api/weather?days=1');
  } catch (e) {
    wx = { ok: false, reason: e.message };
  }
  if (wx && wx.ok && wx.day) {
    if (!URL_HAS_TEMP && wxAuto) applyTemp(wx.day.temp);
  } else {
    // ⚠️ 天气取不到就必须把面板展开 —— 否则「设城市」的入口藏在收起的面板里，
    //    用户被自己的默认值永久关在无天气状态（这一条漏了不报错）。
    togglePanel(true);
  }
  paintWx();
}

function paintWx() {
  const d = (wx && wx.ok && wx.day) ? wx.day : null;

  // 行 1 右侧：城市 · 天气 · 区间（12px 次级信息，不再抢大数字的位置）
  // 只取城市名第一段（「苏州」而不是「苏州 · 江苏 · 中国」）—— 这一条是窄条，
  // 行政层级在这儿没有信息量，挤掉的是天气本身。
  const sum = $('#wxsum');
  if (sum) {
    if (d) {
      sum.textContent = [String(wx.label || '').split(' · ')[0], d.text || '', tempRangeText(d)]
        .filter(Boolean).join(' · ') + (wx.stale ? ' · 旧数据' : '');
      sum.classList.remove('off');
    } else {
      sum.textContent = (wx && wx.need_city) ? '还没设城市' : '没取到天气';
      sum.classList.add('off');
    }
  }

  // 行 2：精简说明
  const lb = $('#templabel');
  if (lb) {
    lb.textContent = (d && !wxAuto)
      ? '手动温度 · 按此挑衣服'
      : '按此温度挑衣服';
  }

  // 档位（搬进面板）
  const seg = $('#biasseg'), box = $('#biasbox');
  if (seg && box) {
    if (!d) { box.hidden = true; seg.innerHTML = ''; }
    else {
      box.hidden = false;
      const bias = wx.bias || 'avg';
      seg.innerHTML = ['am', 'avg', 'pm'].map(k => `<button data-bias="${k}"${
        k === bias ? ' class="on"' : ''}>按${BIAS_LABEL[k]}</button>`).join('');
    }
  }

  // 最低温提示（精简版）
  const adv = $('#wxadvice');
  if (adv) {
    adv.textContent = (d && d.tmin != null)
      ? `最低 ${d.tmin}℃，${d.tmin < 20 ? '早晚建议加层' : '单层足够'}`
      : '';
    adv.hidden = !adv.textContent;
  }

  paintCity();
}

/* 天气拉不到时，在面板里就地给一个搜索框（不用跳页面去设）。 */
function paintCity() {
  const el = $('#wxcity');
  if (!el) return;
  const d = (wx && wx.ok && wx.day) ? wx.day : null;
  if (d) { el.hidden = true; el.innerHTML = ''; return; }
  el.hidden = false;
  const need = wx && wx.need_city;
  el.innerHTML = `
    <div class="note" style="margin:0 0 10px">
      ${need ? '设一次城市，这一屏就会自己填今天的温度。'
             : `没取到天气${wx && wx.reason ? '：' + esc(wx.reason) : ''} —— 用上面的 − / + 一样能用。`}
    </div>
    <div class="row" style="margin-bottom:10px">
      <input id="wxq" placeholder="搜城市，比如 上海" style="flex:1;min-width:150px">
      <button class="btn sm" id="wxgo">设城市</button>
    </div>
    <div id="wxhits"></div>`;
}

/* 档位按钮和城市搜索都长在 #panel 里 —— 事件委托必须跟着搬过来，
   挂在旧的 #wx 上会变成"点了没反应，也不报错"。 */
$('#panel').addEventListener('click', async (e) => {
  const biasBtn = e.target.closest('[data-bias]');
  if (biasBtn) {
    try {
      await API.post('/api/weather/config', { bias: biasBtn.dataset.bias });
    } catch (err) { toast('切换失败：' + err.message); return; }
    wxAuto = true;
    await loadWeather();                 // 换档不用重新联网，缓存里的温度就地重算
    await fetchToday({ reroll: false });
    return;
  }

  if (e.target.id === 'wxgo') {
    const q = ($('#wxq').value || '').trim();
    if (!q) return;
    $('#wxhits').innerHTML = '搜索中 <span class="spin"></span>';
    try { wxHits = (await citySearch(q)).hits || []; }
    catch (err) { wxHits = []; }
    $('#wxhits').innerHTML = cityHitsHtml(wxHits, '点一条设成你的城市。');
    return;
  }

  const hit = e.target.closest('[data-city]');
  if (hit) {
    const h = wxHits[Number(hit.dataset.city)];
    if (!h) return;
    try {
      const r = await saveHomeCity(h);
      toast('城市已设为 ' + r.label);
    } catch (err) { toast('保存失败：' + err.message); return; }
    wxAuto = true;
    await loadWeather();
    await fetchToday({ reroll: false });
  }
});

/* 引导卡片：只在"衣橱还小"的时候出现。
   28 件衣服的衣橱被劝去接模型，等于把长期偏好的位置占掉了。 */
async function refreshVisionCta() {
  try {
    const v = await API.get('/api/vision/config');
    visionOn = !!v.enabled;
  } catch (e) { visionOn = true; }     // 拿不到就当已接上，别在这儿打扰用户
  paintVisionCta();
}

function paintVisionCta() {
  const el = $('#visionCta');
  if (!el) return;
  const n = (data && data.n_items) || 0;
  el.hidden = visionOn || !(n < 8);
}

/* ══════════ 拉搭配 ══════════ */

async function fetchToday(opts) {
  const o = opts || {};
  if (busy) return;
  busy = true;
  const temp = Number($('#temp').value);
  const occ = $('#occ').value;
  // 「围绕某件搭」：session 内有效，**不持久化** —— 存下来的话，第二天打开
  // 会莫名其妙只剩几套搭配，而这行提示在面板收起时是看不见的（静默错位）。
  const anchorVal = ($('#anchor') ? $('#anchor').value : '') || '';

  /* 「换一批」要排除的是**已经看过的那几套组合**，不是把出现过的散件全部扣分。
     ⚠️ 以前传的是"所有出现过的散件"，而后端只把它当扣分 —— 旅行模式池子只有几件时
     等于全体一起扣、排序纹丝不动，于是"换一批"还是同一套（用户报过两次）。
     格式：组内 `-` 连、组间 `|` 隔。 */
  let excludeSets = '';
  if (o.reroll && data && data.outfits && data.outfits.length) {
    excludeSets = data.outfits
      .map(x => (x.items || []).map(it => it.id).join('-'))
      .filter(Boolean).join('|');
  }

  $('#hero').innerHTML = '<div class="card"><div class="muted">算搭配中 <span class="spin"></span></div></div>';
  $('#alts').innerHTML = '';

  try {
    const q = `temp=${temp}&occasion=${encodeURIComponent(occ)}&commute=${encodeURIComponent(commuteMode)}&n=3&save=0`
      + (anchorVal ? '&anchor=' + anchorVal : '')
      + (excludeSets ? '&exclude_sets=' + excludeSets : '')
      + (o.reroll ? '&seed=' + Math.floor(Math.random() * 1e9) : '');
    data = await API.get('/api/today?' + q);
    if (data && data.commute) {
      commuteMode = normCommute(data.commute);
      paintCommute();
    }
  } catch (e) {
    busy = false;
    $('#hero').innerHTML = `<div class="card"><div class="verdict skip"><div class="text">${esc(e.message)}</div></div></div>`;
    return;
  }
  busy = false;
  idx = 0;
  render();
  if (!curDate && !anchorVal) writeTodayCache();
  /* 池子小到一套新的都排不出来（旅行模式常见）→ 明说，别让"换一批"看起来像坏了。 */
  if (o.reroll && data && data.exhausted) {
    toast('能排的就这些了 —— 想换点别的，往衣橱里再加几件，或退出旅行模式看看');
  }
}

/* ══════════ 往后几天（时间轴）══════════
   这一屏以前只能看"今天"。想知道明天冷不冷得翻到计划页 ——
   而计划页排的是"一周不重样"，回答的不是"明天穿什么"。
   这条时间轴只回答一个问题：那天按预报的温度，衣橱撑不撑得住。

   ⚠️ `curDate` **不持久化**（跟温度/场合不一样）：
   它是"我现在在看哪天"，是会话内的临时视角。
   存进 localStorage 的话，明天打开会停在昨天点的那天上 —— 静默错位。 */
let curDate = '';
let tlData = null;

async function loadTimeline() {
  const el = $('#timeline');
  const occ = $('#occ').value;
  let tl;
  try {
    tl = await API.get('/api/timeline?days=7'
      + '&commute=' + encodeURIComponent(commuteMode)
      + (occ ? '&occasion=' + encodeURIComponent(occ) : ''));
  } catch (e) {
    // 取不到就整块收起 —— 这只是"多给一眼"的信息，不该在它上面报错打断主流程。
    el.hidden = true;
    return;
  }
  tlData = tl;
  if (!tl.ok || !(tl.days || []).length) {
    el.hidden = false;
    el.innerHTML = `<h2>往后几天</h2>
      <div class="muted" style="font-size:13px">${esc(
        tl.reason || '天气还取不到，先设一次城市。')}
        ${tl.need_city ? ' <a href="/settings">去设置</a>' : ''}</div>`;
    return;
  }
  el.hidden = false;
  renderTimeline();
  if (!curDate) writeTodayCache();
}

function renderTimeline() {
  const tl = tlData;
  if (!tl) return;
  const sel = curDate || tl.today;
  $('#timeline').innerHTML = `
    <h2>往后几天 <span class="tag">${esc(tl.city || '')}</span>${tl.stale
      ? ' <span class="tag warn">旧预报</span>' : ''}</h2>
    <div class="tlrows">
      ${tl.days.map(d => {
        const on = d.date === sel;
        const name = d.is_today ? '今天' : (d.is_tomorrow ? '明天' : d.weekday);
        const sub = (d.is_today || d.is_tomorrow) ? d.weekday : d.date.slice(5);
        return `<button class="tlrow${on ? ' on' : ''}"
                        data-tl-date="${d.date}" data-tl-temp="${d.temp}"
                        aria-pressed="${on ? 'true' : 'false'}">
          <span class="tlday">${name}<i>${sub}</i></span>
          <span class="tlwx">${d.temp}℃ <em>${esc(d.text || '')}</em></span>
          <span class="tln${d.wearable ? '' : ' bad'}">${
            d.wearable ? d.n_cores + ' 种' : '穿不出'}</span>
        </button>`;
      }).join('')}
    </div>
    <div class="note">点日期预览当天搭配</div>`;
}

/* 点时间轴：切温度 + 记下在看哪天。温度仍然是唯一状态源（#temp），
   时间轴只是又一处"读数的入口"——跟步进器、大数字一样。 */
$('#timeline').addEventListener('click', (e) => {
  const b = e.target.closest('[data-tl-date]');
  if (!b) return;
  curDate = b.dataset.tlDate;
  const t = Number(b.dataset.tlTemp);
  if (Number.isFinite(t)) { $('#temp').value = t; paintTemp(); }
  renderTimeline();
  fetchToday({ reroll: false });
});

/* ══════════ 渲染 ══════════ */

/* 传了 iso 就显示那天（时间轴上点过去之后），不传就是今天。 */
function dateText(iso) {
  if (iso) {
    const [y, m, d] = iso.split('-').map(Number);
    const dt = new Date(y, m - 1, d);
    return `${m}月${d}日 周${'日一二三四五六'[dt.getDay()]}`;
  }
  const d = new Date();
  return `${d.getMonth() + 1}月${d.getDate()}日 周${'日一二三四五六'[d.getDay()]}`;
}

/* 标题里只放"9月28日" —— 带星期就顶到 tag 上去了。 */
function shortDate(iso) {
  const [, m, d] = iso.split('-').map(Number);
  return `${m}月${d}日`;
}

/* 顶栏副标题是 `text-overflow: ellipsis` —— 超了会**静默截断**，不报错。
   这里量一次，超了就丢掉最后一段（叠穿数），保住前面更重要的信息。 */
function setSub(text) {
  const el = $('#sub');
  el.textContent = text;
  if (el.scrollWidth && el.clientWidth && el.scrollWidth > el.clientWidth) {
    const parts = text.split(' · ');
    if (parts.length > 2) el.textContent = parts.slice(0, -1).join(' · ');
  }
}

function render() {
  if (!data) return;

  // 旅行模式的状态条**先画**：它在最上面，而且空态时也必须能"一键退出" ——
  // 否则清单里的衣服被删光 → 排不出来 → 页面上找不到地方关掉它，人就被关在门外。
  renderKit(data.kit);
  renderAnchorBar(data.anchor);
  renderAvoided(data);

  if (data.empty) {
    // 引导只在"衣服太少"时出现。之前无条件显示，28 件衣服的衣橱也会被劝去录入。
    renderGuide(data.n_items < 8);
    paintVisionCta();
    // 空态也必须画洗衣篮 —— 否则洗光了就没地方点「恢复」，用户直接被关在门外。
    renderLaundry(data);
    $('#sub').textContent = data.n_items ? `${dateText(curDate)} · ${data.n_items} 件在库` : '';
    $('#hero').innerHTML = data.reason === 'no_items'
      ? `<div class="card"><div class="empty">
           衣橱里还没有单品。<br>
           <span class="muted" style="font-size:13px">先录 10 件左右，这一屏就有东西了。</span><br><br>
           <a class="btn primary" href="/wardrobe">去录入</a>
         </div></div>`
      : (data.reason === 'all_stored'
        ? `<div class="card"><div class="empty">
             衣服都在换季衣橱里了。<br>
             <span class="muted" style="font-size:13px">已收纳 ${data.n_stored || 0} 件，去取出一些就能继续搭配。</span><br><br>
             <a class="btn primary" href="/wardrobe">去取出几件</a>
           </div></div>`
      // 「衣橱是空的」和「今天没衣服穿」是两件事，不能共用一句话
      : (data.reason === 'all_washed'
        ? `<div class="card"><div class="empty">
             衣服都在洗，今天没得穿。<br>
             <span class="muted" style="font-size:13px">点下面的「全部恢复」把它们放回来。</span>
           </div></div>`
        // 「围绕某件搭」搭不出来：**这不是故障**，得说清是哪一头卡住的
        : (data.reason === 'anchor_empty'
          ? renderAnchorEmpty(data)
          // 「全被你不喜欢掉了」—— 和"洗光了"同样要有出口，否则人被关在门外
          : (data.reason === 'all_disliked'
            ? `<div class="card"><div class="empty">
                 今天不喜欢的太多了，没得挑了。<br>
                 <span class="muted" style="font-size:13px">下面那张卡可以逐件放回来。</span>
               </div></div>`
            : renderNoOutfit(data)))));
    return;
  }

  renderGuide(data.n_items < 8);
  paintVisionCta();
  const cores = (data.cores != null) ? data.cores : data.candidates;
  const variants = data.variants || 0;
  // ⚠️ 副标题和 25px 的标题共用一行宽度，且是 ellipsis。
  // 加日期后实测约 250px（可用约 282px）—— setSub 里还有一道兜底。
  // 点了时间轴之后这里要跟着换成那天的日期，否则"在看哪天"没有任何显示。
  // 锚定时先说"围绕谁"—— 否则只看到"3 种搭配"，会以为衣橱变差了
  setSub(data.anchor
    ? `围绕「${data.anchor.name}」· ${cores} 种搭配`
    : `${dateText(curDate)} · ${cores} 种搭配`);

  const o = data.outfits[idx];
  if (!o) return;

  const byLlm = !!data.llm_used && !data.llm_error;
  const isFuture = !!curDate && !!tlData && curDate !== tlData.today;

  $('#hero').innerHTML = `
    <div class="card">
      <h2>${isFuture ? `${esc(shortDate(curDate))}穿这套` : '今天穿这套'}
        <span class="tag ${data.llm_error ? 'warn' : (byLlm ? 'ok' : '')}">${
          byLlm ? '模型排过序'
            : (data.llm_error ? '模型没回应' : '本地排序')}</span>
      </h2>
      <div class="outfit">
        ${o.items.map(it => `
          <div class="oi">
            <div class="oi-media">
              ${thumbHtml(it)}
              <button class="oi-retake" type="button" data-retake="${it.id}">重拍</button>
            </div>
            <div class="oi-info">
              <div class="oi-nm">${colorDot(it.color_hex)}${esc(it.name)}</div>
              <div class="oi-meta">${esc(slotName(it.slot))} · ${esc(it.category || '')}
                ${it.is_signature ? '<span class="tag ok">本命</span>' : ''}</div>
              <!-- 上下分离胶囊，彻底避免左右并排误触 -->
              <div class="oi-acts">
                <button class="wash" data-wash="${it.id}"
                        title="这件今天不参与搭配">洗了</button>
                <button class="dislike" data-dislike="${it.id}"
                        title="不喜欢这件（不是这一整套）">不喜欢</button>
              </div>
            </div>
          </div>`).join('')}
      </div>

      <div class="reason">${esc(o.llm_reason || o.reason)}</div>
      ${(o.notes && o.notes.length) ? `<div class="note">${o.notes.map(esc).join(' · ')}</div>` : ''}
      ${data.llm_error ? `<div class="note" style="color:var(--red)">
        模型未响应：${esc(data.llm_error)}（已用本地排序）。<a href="/settings">去设置</a>
      </div>` : ''}

      ${isFuture ? `
        <div class="note" style="margin-top:12px">预览 <b>${esc(dateText(curDate))}</b></div>
        <div class="row" style="margin-top:10px">
          <button class="btn" data-act="skip" style="flex:1">换一批</button>
          <button class="btn" data-act="today-view">回到今天</button>
        </div>`
      : `
        <div class="row actrow">
          <button class="btn ok" data-act="wear" style="flex:1">就穿这套</button>
          <button class="btn" data-act="skip">换一批</button>
        </div>

        <div class="row feelrow">
          <span class="feel-lb">体感</span>
          <button class="feellink" data-feel="cold">偏冷</button>
          <button class="feellink" data-feel="hot">偏热</button>
        </div>`}
      <div class="note" id="fbmsg"></div>
    </div>`;

  $('#alts').innerHTML = data.outfits.length > 1 ? `
    <div class="card">
      <h2>备选搭配</h2>
      ${data.outfits.map((x, i) => `
        <div class="alt${i === idx ? ' on' : ''}" data-i="${i}">
          <div class="altstrip">
            ${x.items.map(it => it.img_display
              ? `<img src="${esc(it.img_display)}" alt="">`
              : `<div class="ph"></div>`).join('')}
          </div>
          <div class="altbody">
            <div class="alt-h">第 ${i + 1} 套${
              byLlm ? '' : ` <span class="muted">${Math.round(x.score)} 分</span>`}</div>
            <div class="alt-line">${esc(altDiff(o, x))}</div>
          </div>
        </div>`).join('')}
    </div>` : '';

  // 「这些今天穿不上」已搬去体检页（第一眼不该是这个温度用不到的件）。
  renderMySets(data);
  renderLaundry(data);
}

/* 跟当前这套差在哪。只报"换了几件、换成什么" ——
   名字一长串读起来累，缩略图已经在左边了。 */
function altDiff(cur, other) {
  const have = new Set((cur.items || []).map(it => it.id));
  const added = (other.items || []).filter(it => !have.has(it.id));
  if (!added.length) return '就是这一套的单品';
  const names = added.slice(0, 2).map(it => it.name).join('、');
  return `换了 ${added.length} 件 · ${names}${added.length > 2 ? ' 等' : ''}`;
}

/* 洗衣篮。
   它是一条**状态提示**，不是一个功能面板 —— 所以做得尽量轻：
   一行字 + 一个「全部恢复」。
   每件衣服的名字本身是个按钮，点一下**单件放回**（误点了、或者先干的先收回来）。 */
/* ══════════ 旅行模式（随身清单）══════════
   人在外面那几天，衣橱里大半的衣服**根本不在身边**。这一屏原本只认完整衣橱，
   于是推出来的全是留在家里的大衣 —— 用户只能一件件点「洗了」手工排掉，
   而且第二天打开又要重来一遍。

   清单从哪来：计划页排完一趟行程，会把**它实际带的那几件**连同逐天温度一起
   存进 localStorage（`capsule.trips[].items`）。所以这里只做"挑一趟 + 开/关"，
   **不重排一遍** —— 重排要重新查天气，而旅程一旦过了预报期就取不到温度，
   那时这个功能反而不可用；存下来的清单则永远可用（带出去哪几件不随天气变）。 */

const LS_TRIP = 'capsule.trips';

function savedTrips() {
  try {
    const v = JSON.parse(localStorage.getItem(LS_TRIP));
    return (Array.isArray(v) ? v : []).filter(t => t && (t.items || []).length);
  } catch (e) { return []; }
}

/** 2026-10-16 → 10/16。状态条那一行要装下"哪趟 + 几天 + 几件"，日期必须短。 */
function fmtMD(iso) {
  const m = String(iso || '').match(/^(\d{4})-(\d{2})-(\d{2})$/);
  return m ? `${Number(m[2])}/${Number(m[3])}` : String(iso || '');
}

/* 「围绕某件搭」的常驻入口/状态。
   没选 = 入口（点了展开「调」面板并聚焦到那一条）；选了 = 状态 + 清除。 */
function renderAnchorBar(a) {
  const bar = $('#anchorbar');
  if (!bar) return;
  if (a && a.id) {
    const found = anchorItems.find(x => Number(x.id) === Number(a.id));
    const thumb = (found && found.img_display)
      ? `<img class="athumb" src="${esc(found.img_display)}" alt="">`
      : '';
    bar.innerHTML = `<span class="atag">围绕</span>`
      + `<button type="button" class="achange" id="anchorOpen">${thumb}<span>${esc(a.name)}</span></button>`
      + `<button type="button" class="aclear" id="anchorClearTop">清除</button>`;
  } else {
    bar.innerHTML = `<button type="button" class="abtn" id="anchorOpen">围绕某件搭（看图选衣） ›</button>`;
  }
}

$('#anchorbar').addEventListener('click', async (e) => {
  if (e.target.closest('#anchorClearTop')) {
    await selectAnchor('');
    return;
  }
  if (e.target.closest('#anchorOpen')) {
    await openAnchorSheet();
  }
});

function renderKit(k) {
  const bar = $('#kitbar');
  if (!bar) return;
  const sheet = $('#kitsheet');
  if (sheet) sheet.hidden = true;

  if (k) {
    bar.hidden = false;
    const span = k.start && k.end && k.end !== k.start
      ? `${fmtMD(k.start)}–${fmtMD(k.end)}` : fmtMD(k.start || '');
    bar.innerHTML = `<span class="kittag">旅行模式</span>`
      + `<button class="kitbtn" id="kitExit">退出</button>`
      + `<span class="kittext">仅用 <b>${k.n_items}</b> 件 · ${esc(k.label)}`
      + `${span ? ' · ' + esc(span) : ''}</span>`;
    return;
  }

  const trips = savedTrips();
  if (!trips.length) { bar.hidden = true; return; }
  bar.hidden = false;
  bar.innerHTML = `<button class="kitbtn" id="kitOpen">开启旅行模式 ›</button>`;
}

function openKitSheet() {
  const sheet = $('#kitsheet');
  const trips = savedTrips();
  if (!sheet || !trips.length) return;
  const today = new Date().toISOString().slice(0, 10);
  sheet.hidden = false;
  sheet.innerHTML = `
    <h2>选一趟排过的行程 <span class="muted" style="font-weight:400;font-size:12px">这几天只从它带的衣服里挑</span></h2>
    ${trips.map((t, i) => `
      <div class="partner">
        <div class="nm">${esc(t.label || t.key || '行程')}
          <div class="muted" style="font-size:12px">${esc(
            (t.segs || []).map(s => s.city || s.label).join(' › '))} · 共 ${t.n_days || '?'} 天 · 带 ${(t.items || []).length} 件</div>
        </div>
        <button class="btn sm primary" data-kit="${i}">用这趟</button>
      </div>`).join('')}
    <div class="grid2" style="margin-top:10px">
      <div><label>出发日期</label><input type="date" id="kitStart" value="${today}"></div>
    </div>
    <div class="note">开启之后，首页只会从<b>这趟带的衣服</b>里挑 —— 不用再一件件点「洗了」。
      随时可以退出，不影响衣橱本身。</div>
    <div class="row" style="margin-top:10px"><button class="btn" id="kitCancel">取消</button></div>`;
}

async function useKit(i) {
  const t = savedTrips()[i];
  if (!t) return;
  const el = $('#kitStart');
  const start = (el && el.value) || new Date().toISOString().slice(0, 10);
  const nDays = t.n_days || (t.segs || []).reduce((a, s) => a + (Number(s.days) || 1), 0) || 1;
  try {
    await API.post('/api/kit', {
      label: t.label || t.key || '旅行', start, n_days: nDays,
      item_ids: t.items || [], temps: t.temps || [],
    });
  } catch (e) { toast('没开成：' + (e && e.message ? e.message : e)); return; }
  toast('旅行模式已开 —— 只从这趟带的衣服里挑');
  await fetchToday({ reroll: false });
}

async function exitKit() {
  try { await API.del('/api/kit'); }
  catch (e) { toast('没退成：' + (e && e.message ? e.message : e)); return; }
  toast('已退出旅行模式，回到完整衣橱');
  await fetchToday({ reroll: false });
}

$('#kitbar').addEventListener('click', async e => {
  if (e.target.closest('#kitOpen')) { openKitSheet(); return; }
  if (e.target.closest('#kitExit')) { await exitKit(); }
});

$('#kitsheet').addEventListener('click', async e => {
  const pick = e.target.closest('[data-kit]');
  if (pick) { await useKit(Number(pick.dataset.kit)); return; }
  if (e.target.closest('#kitCancel')) { $('#kitsheet').hidden = true; }
});

function renderLaundry(data) {
  const el = $('#laundry');
  const rows = (data && data.washed) || [];
  if (!rows.length) { el.hidden = true; el.innerHTML = ''; return; }
  el.hidden = false;
  el.innerHTML = `
    <div class="row" style="flex-wrap:nowrap;gap:10px">
      <div style="flex:1;min-width:0;font-size:14px;font-weight:600;letter-spacing:.01em">
        洗衣篮 <b>${rows.length}</b> 件${data && data.dryer_auto_clear
          ? ' <span class="muted" style="font-size:12px;font-weight:400">· 烘干机明天自动放回</span>'
          : ''}
      </div>
      <button class="btn sm" data-act="unwash-all">全部恢复</button>
    </div>
    <div class="wash-chips">
      ${rows.map(it => `<button class="wash-chip" data-unwash="${it.id}"
        title="放回搭配">${esc(it.name)}</button>`).join('')}
    </div>`;
}

function renderMySets(data) {
  const el = $('#mysets');
  const rows = data.sets || [];
  if (!rows.length) {
    el.hidden = false;
    el.innerHTML = `
      <h2>我搭的套装</h2>
      <div class="muted" style="font-size:13px">暂无套装</div>
      <div class="row" style="margin-top:10px"><a class="btn sm" href="/sets">去搭第一套</a></div>`;
    return;
  }
  el.hidden = false;
  el.innerHTML = `
    <h2>我搭的套装 <span class="tag info">${rows.length} 套</span></h2>
    ${rows.map(s => `
      <div class="setrow">
        <div class="sh">
          <span class="sn">${esc(s.set_name || '我的套装')}</span>
          <span class="tag">${s.items.length} 件</span>
        </div>
        <div class="strip" style="margin-top:7px">
          ${s.items.map(it => `
            <div class="si">
              ${it.img_display
                ? `<img src="${esc(it.img_display)}" alt="">`
                : `<div class="ph">${esc(slotName(it.slot))}</div>`}
              <div class="n">${esc(it.name)}</div>
            </div>`).join('')}
        </div>
        <div class="row" style="margin-top:10px">
          <button class="btn sm ok" data-set-wear="${s.set_id}">今天穿这套</button>
        </div>
      </div>`).join('')}
    <div class="row" style="margin-top:10px"><a class="btn sm" href="/sets">管理套装</a></div>`;
}

function renderGuide(show) {
  const g = $('#guide');
  if (!show) { g.hidden = true; return; }
  g.hidden = false;
  g.innerHTML = `
    <h2>快速开始</h2>
    <div class="steps">
      <div class="step"><b>1</b><div>去「录入」拍进常穿的衣服，点选槽位即可。</div></div>
      <div class="step"><b>2</b><div>回到今日页，按当前温度看搭配。</div></div>
      <div class="step"><b>3</b><div>确定穿搭后点「就穿这套」。</div></div>
    </div>
    <div class="row" style="margin-top:10px"><a class="btn primary" href="/wardrobe">去录入</a></div>`;
}

/* 空态：说清是哪一层卡住了，而不是让用户自己猜。
   这一块以前只会说"多半是某一层缺件"，等于把问题丢回给用户。 */
/* 「围绕某件搭」搭不出来。**这不是故障**，是条件冲突 ——
   含糊地说一句"搭不出来"，用户不知道该改什么，所以按原因分两句话。 */
function renderAnchorEmpty(data) {
  const nm = (data.anchor && data.anchor.name) || '这件';
  const h = data.anchor_hint || {};
  let why;
  if (h.kind === 'washed') {
    why = `「${esc(nm)}」已放入洗衣篮，不参与搭配。点下面洗衣篮可放回，或取消围绕。`;
  } else if (h.kind === 'disliked') {
    why = `「${esc(nm)}」今天已标为不喜欢。可在下面放回，或取消围绕。`;
  } else if (h.kind === 'temp') {
    why = `它在 ${h.temp_min}~${h.temp_max}℃ 才穿得上，现在是 ${data.temp}℃。
           把温度调到它的范围，或者换个锚定单品。`;
  } else if (h.kind === 'pair') {
    why = `这个条件下没有能和它配成完整一套的单品。
           换个场合试试，或者先取消锚定、看整体搭配。`;
  } else if (h.kind === 'missing') {
    why = '它已经不在衣橱里了（可能被删了）。';
  } else {
    why = '当前条件下排不出含它的搭配。';
  }
  return `<div class="card"><div class="empty">
      围绕「${esc(nm)}」搭不出来<br>
      <span class="muted" style="font-size:13px">${why}</span><br><br>
      <button class="btn" id="anchorClear">取消围绕</button>
    </div></div>`;
}

function renderNoOutfit(data) {
  const d = data.diag || {};
  const near = d.nearest_temp;
  const rows = (d.layers || []).map(l => {
    const bad = l.required && !l.eligible;
    const mark = bad ? '✕' : (l.eligible ? '' : '—');
    return `<div class="partner">
      <div class="nm">${esc(l.name)}${l.required ? '' : ' <span class="muted">可选</span>'}</div>
      <div class="cnt"${bad ? ' style="color:var(--red)"' : ''}>
        ${l.eligible} / ${l.pool} 件合格 ${mark}
      </div></div>`;
  }).join('');

  return `
    <div class="card">
      <h2>这个温度穿不出搭配</h2>
      <div class="empty" style="padding:6px 0 2px">
        ${esc(d.hint || '衣橱在这个温度 + 场合下没有合法组合。')}
      </div>
      ${rows}
      ${data.n_washed ? `<div class="note">其中 <b>${data.n_washed}</b> 件正在洗涤中 ——
        放回来可能就有解了（下面那条「全部恢复」）。</div>` : ''}
      ${near != null ? `
        <div class="row" style="margin-top:12px">
          <button class="btn primary" data-act="jumptemp" data-t="${near}">
            把温度调到 ${near}℃ 看看
          </button>
        </div>` : ''}
      <div class="row" style="margin-top:10px">
        <a class="btn" href="/wardrobe">去录入</a>
        <a class="btn" href="/stats">衣橱体检</a>
      </div>
    </div>`;
}

/* ══════════ 交互 ══════════ */

$('#hero').addEventListener('click', async (e) => {
  const retake = e.target.closest('[data-retake]');
  if (retake) {
    const id = Number(retake.dataset.retake);
    PhotoStudio.retake(async payload => {
      const updated = await API.patch('/api/items/' + id, payload);
      for (const outfit of (data?.outfits || [])) {
        for (const item of outfit.items) {
          if (item.id === id) item.img_display = updated.img_display;
        }
      }
      render();
      writeTodayCache();
    });
    return;
  }

  // 空态里的「取消围绕」：把锚定清掉，回到整个衣橱
  if (e.target.closest('#anchorClear')) {
    await selectAnchor('');
    return;
  }

  // 「不喜欢」先处理：它是**按件**的（不是这一套），跟搭配反馈无关。
  const dis = e.target.closest('[data-dislike]');
  if (dis) { await dislikeItem(Number(dis.dataset.dislike), dis); return; }

  // 穿完的体感：偏冷 / 偏热 → 调舒适线
  const fil = e.target.closest('[data-feel]');
  if (fil) { await sendFeel(fil.dataset.feel, fil); return; }

  // 「洗了」：它跟搭配反馈无关，而且这个按钮就长在反馈按钮上方一格
  const w = e.target.closest('[data-wash]');
  if (w) { await setWashed(Number(w.dataset.wash), true, w); return; }

  const btn = e.target.closest('[data-act]');
  if (!btn) return;
  const act = btn.dataset.act;

  // 空态里的"把温度调到 N℃"跟搭配反馈无关，先处理掉
  if (act === 'jumptemp') {
    const t = Number(btn.dataset.t);
    if (!Number.isFinite(t)) return;
    setTemp(t);
    return;
  }

  // 在看"往后几天"时给的出路：回到今天（同时把日期和温度一起还原）。
  if (act === 'today-view') {
    curDate = '';
    const d0 = tlData && tlData.days.find(x => x.is_today);
    if (d0) { $('#temp').value = d0.temp; paintTemp(); }
    renderTimeline();
    fetchToday({ reroll: false });
    return;
  }

  const o = data && data.outfits && data.outfits[idx];
  if (!o) return;

  const gesture = act === 'wear' ? 'auto_worn' : 'skipped';
  try {
    const fb = await API.post('/api/today/feedback', {
      outfit_id: o.outfit_id || null,
      gesture,
      items: (o.items || []).map(it => ({ id: it.id, slot: it.slot })),
      temp: Number($('#temp').value),
      occasion: $('#occ').value || null,
      score: o.score ?? null,
    });
    if (fb && fb.outfit_id) o.outfit_id = fb.outfit_id;
  } catch (err) {
    toast('记录失败：' + err.message);
    return;
  }

  if (act === 'wear') {
    $('#fbmsg').textContent = '记下了 —— 这几件今天的穿着次数 +1，之后会优先给你没穿过的组合。';
    toast('已记录，今天这套锁定');
    await fetchToday({ reroll: false });
    return;
  }
  /* 底部不再有「整套不喜欢」：不喜欢是**按件**的（每件衣服自己那一行），
     见 dislikeItem()。这里只剩「换一批」= skipped（整套级信号，喂成对权重）。 */
  await fetchToday({ reroll: true });
});

/* ══════════ 洗衣篮 ══════════
   「洗了」= 这件今天不参与搭配。**只影响这一屏** ——
   计划页的一周 / 旅行照旧按"你衣柜里有什么"排（后端只在 `/api/today`
   这一条路径上剔除，见 app/main.py 里那段注释）。 */

/* 「不喜欢」一件衣服（**不是这一套**）。
   按件记账 → 权重降一点（单次不打死，见 outfits.py 的 Beta 说明）；
   累计到阈值才提一句"要不要淘汰"—— 每点一次都念会很烦。 */
async function dislikeItem(id, btn) {
  if (!Number.isFinite(id)) return;
  if (btn) btn.disabled = true;
  let r = null;
  try {
    r = await API.post('/api/items/' + id + '/dislike', {});
  } catch (err) {
    if (btn) btn.disabled = false;
    toast('没记上：' + (err && err.message ? err.message : err));
    return;
  }
  const n = r && r.dislike_n;
  const at = (r && r.hint_at) || 3;
  const kk = r && r.kit;
  let msg = `已把「${r.name}」从今天的搭配里排掉`;
  if (kk && kk.emptied) msg += '；这趟清单空了，已退出旅行模式';
  else if (kk) msg += `；也丢出了这趟清单（还剩 ${kk.n_items} 件）`;
  if (n >= at) msg += ` —— 已经 ${n} 次了，体检页有「待淘汰」清单`;
  toast(msg);
  // **必须重排**：这件已经从候选里排掉了（用户要的就是"不能包含这一件"），
  // 页面还留着它反而是前后不一致。要放回来去下面那张「今天不喜欢」卡。
  await fetchToday({ reroll: false });
  loadTimeline();
}

/* 穿完的体感：偏冷 / 偏热。
   动的是**舒适线**（prefs.comfort），不是某件衣服的保暖值 —— 理由见 app/feel.py。
   ⚠️ 记完**不重排**：用户正在看这一套，你因为他说了句"有点冷"就把搭配全换掉，
   会让人以为点错了。改到的数在 toast 里说清楚，下次刷新自然生效。 */
async function sendFeel(verdict, btn) {
  const o = data && data.outfits && data.outfits[idx];
  if (!o) return;
  if (btn) btn.disabled = true;
  let r = null;
  try {
    r = await API.post('/api/feel', {
      outfit_id: o.outfit_id || null,
      verdict,
      temp: Number($('#temp').value),
      items: (o.items || []).map(it => ({ id: it.id, slot: it.slot })),
      occasion: $('#occ').value || null,
      score: o.score ?? null,
    });
    if (r && r.outfit_id) o.outfit_id = r.outfit_id;
  } catch (err) {
    if (btn) btn.disabled = false;
    toast('没记上：' + (err && err.message ? err.message : err));
    return;
  }
  if (btn) btn.disabled = false;
  const moved = Number(r && r.moved) || 0;
  if (!moved) {
    // 已经顶到上下限（18 / 28℃）—— 不说清楚的话，用户会以为点了没反应
    toast(`舒适线已经到头了（${r.comfort_after}℃），再调就没意义了`);
    return;
  }
  const dir = verdict === 'cold' ? '更怕冷' : '更耐热';
  toast(`记下了 —— 按「你${dir}」算：舒适线 ${r.comfort_before} → ${r.comfort_after}℃`);
}

async function setWashed(id, washed, btn) {
  if (!Number.isFinite(id)) return;
  if (btn) btn.disabled = true;
  try {
    await API.post('/api/laundry', { item_id: id, washed });
  } catch (err) {
    // 绝不静默失败：按钮恢复可点，并把原因说出来
    if (btn) btn.disabled = false;
    toast('没改成：' + (err && err.message ? err.message : err));
    return;
  }
  // 重算一遍 —— 洗掉的那件就不在搭配里了。这才是"不会再搭配这件"。
  await fetchToday({ reroll: false });
  loadTimeline();
}

/* 今天「不喜欢」掉的件。**必须给恢复入口** —— "不喜欢"是可以反悔的，
   没有出口的话点错一件就只能等明天（那是把用户关在门外）。
   样式复用洗衣篮那套 chips，不另起一套视觉语言。 */
function renderAvoided(data) {
  const el = $('#avoided');
  if (!el) return;
  const rows = (data && data.avoided) || [];
  if (!rows.length) { el.hidden = true; el.innerHTML = ''; return; }
  el.hidden = false;
  el.innerHTML = `
    <div class="row" style="flex-wrap:nowrap;gap:10px">
      <div style="flex:1;min-width:0;font-size:14px;font-weight:600;letter-spacing:.01em">
        今天不喜欢 <b>${rows.length}</b> 件
      </div>
      <button class="btn sm" data-act="unavoid-all">全部恢复</button>
    </div>
    <div class="wash-chips">
      ${rows.map(it => `<button class="wash-chip" data-unavoid="${it.id}"
        title="放回今日候选">${esc(it.name)}</button>`).join('')}
    </div>`;
}

async function unAvoid(id, btn) {
  try { await API.del('/api/avoid/' + id); }
  catch (err) {
    if (btn) btn.disabled = false;
    toast('没恢复成：' + (err && err.message ? err.message : err));
    return;
  }
  await fetchToday({ reroll: false });
  loadTimeline();
}

$('#avoided').addEventListener('click', async (e) => {
  const one = e.target.closest('[data-unavoid]');
  if (one) { await unAvoid(Number(one.dataset.unavoid), one); return; }
  const all = e.target.closest('[data-act]');
  if (!all || all.dataset.act !== 'unavoid-all') return;
  all.disabled = true;
  try {
    const cur = await API.get('/api/avoid');
    for (const it of (cur.items || [])) await API.del('/api/avoid/' + it.id);
  } catch (err) {
    all.disabled = false;
    toast('恢复失败：' + (err && err.message ? err.message : err));
    return;
  }
  toast('都放回来了');
  await fetchToday({ reroll: false });
  loadTimeline();
});

$('#laundry').addEventListener('click', async (e) => {
  // 先判单件（它的属性名跟「全部恢复」不是同一个），再判整条
  const one = e.target.closest('[data-unwash]');
  if (one) { await setWashed(Number(one.dataset.unwash), false, one); return; }

  const all = e.target.closest('[data-act]');
  if (!all || all.dataset.act !== 'unwash-all') return;
  all.disabled = true;
  try {
    await API.post('/api/laundry/reset', {});
  } catch (err) {
    all.disabled = false;
    toast('恢复失败：' + (err && err.message ? err.message : err));
    return;
  }
  toast('都放回来了');
  await fetchToday({ reroll: false });
  loadTimeline();
});

$('#alts').addEventListener('click', (e) => {
  const el = e.target.closest('.alt');
  if (!el) return;
  idx = Number(el.dataset.i);
  render();
  writeTodayCache();
  window.scrollTo({ top: 0, behavior: 'smooth' });
});

/* 「今天穿这套」—— 自己搭的套装。
   走的是后端 /api/sets/{id}/use：落一条 outfit 记录 + auto_worn，
   和推荐那几条**完全同一条反馈路径**，所以穿着次数和权重都照常累加。 */
$('#mysets').addEventListener('click', async (e) => {
  const btn = e.target.closest('[data-set-wear]');
  if (!btn || btn.disabled) return;
  btn.disabled = true;
  const label = btn.textContent;
  btn.textContent = '记着…';
  try {
    const r = await API.post('/api/sets/' + btn.dataset.setWear + '/use', {
      temp: Number($('#temp').value) || 20,
      occasion: $('#occ').value || null,
    });
    toast(`穿上了「${r.name}」—— 这几件今天的穿着次数 +1`);
    // ⚠️ 这里**不能**先占用全局 busy：fetchToday 开头就 `if (busy) return`，
    // 那样这次刷新会被自己吞掉（"点了没反应"的经典写法）。
    await fetchToday({ reroll: false });
  } catch (err) {
    toast('没记上：' + err.message);
  } finally {
    // 刷新成功后这张卡会被整块重画、按钮已经不是原来那个了 ——
    // 只有还连着文档时才需要恢复（否则会写到一个已经扔掉的节点上）。
    if (btn.isConnected) { btn.disabled = false; btn.textContent = label; }
  }
});

boot();
