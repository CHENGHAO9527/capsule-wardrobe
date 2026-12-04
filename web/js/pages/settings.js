const $ = s => document.querySelector(s);
let cfg = null;

async function load() {
  try {
    cfg = await API.get('/api/vision/config');
  } catch (e) {
    $('#status').innerHTML = `<div class="verdict skip"><div class="text">读不到配置：${esc(e.message)}</div></div>`;
    return;
  }
  renderStatus();
  const base = cfg.presets.some(p => p.base_url === $('#base').value);
  $('#provider').innerHTML = '<option value="">— 选一个 —</option>' +
    cfg.presets.map(p => `<option value="${p.id}"${p.id === cfg.provider ? ' selected' : ''}>${esc(p.label)}</option>`).join('') +
    '<option value="__custom"' + (!cfg.provider ? ' selected' : '') + '>自定义（自行填写）</option>';
  if (!$('#base').value) $('#base').value = cfg.base_url || '';
  if (!$('#model').value) $('#model').value = cfg.model || '';
  $('#timeout').value = cfg.timeout || 90;
  $('#noThink').checked = !!cfg.no_think;
  $('#key').placeholder = cfg.has_key ? '已保存（留空 = 不修改）' : '粘贴你的 Key';
  showHint();
}

function renderStatus() {
  const on = cfg.enabled;
  $('#head').textContent = on ? '已启用' : (cfg.configured ? '已填但未启用' : '未配置');
  $('#status').innerHTML = on
    ? `<div class="verdict buy"><div class="label">已启用</div>
         <div class="text">模型 <b>${esc(cfg.model)}</b><br>
         <span class="muted" style="font-size:12px">${esc(cfg.base_url)}</span></div></div>
       <div class="note">现在去「录入」页拖照片，会自动填好字段；「今日」页的搭配也会有模型排序。</div>`
    : `<div class="verdict compare"><div class="label">还没接上</div>
         <div class="text">在下面选一个服务商、粘上 API Key，就能开始自动识别。</div></div>
       <div class="note">不接也能用 —— 录入时每件点一下槽位而已。</div>`;
}

function showHint() {
  const id = $('#provider').value;
  const p = cfg.presets.find(x => x.id === id);
  $('#hint').textContent = p ? p.hint : '自己填接口地址和模型名（任何 OpenAI 兼容接口都行）。';
  if (!p) return;
  const isStale = v => !v || cfg.presets.some(x => x.base_url === v || x.model === v);
  if (isStale($('#base').value)) $('#base').value = p.base_url;
  if (isStale($('#model').value)) $('#model').value = p.model;
}

// 换服务商时同步思考模式开关；载入时不覆盖已保存的值
$('#provider').addEventListener('change', () => {
  showHint();
  const p = cfg.presets.find(x => x.id === $('#provider').value);
  if (p) $('#noThink').checked = !!p.no_think;
});

function body() {
  const provider = $('#provider').value;
  const b = {
    provider: provider === '__custom' ? '' : provider,
    base_url: $('#base').value.trim(),
    model: $('#model').value.trim(),
    timeout: Number($('#timeout').value) || 90,
    no_think: $('#noThink').checked,
  };
  if ($('#key').value.trim()) b.api_key = $('#key').value.trim();
  return b;
}

$('#save').addEventListener('click', async () => {
  $('#msg').innerHTML = '保存中 <span class="spin"></span>';
  try {
    const b = body();
    b.enabled = true;
    cfg = await API.post('/api/vision/config', b);
    $('#key').value = '';
    $('#msg').textContent = cfg.enabled
      ? '已保存并启用。建议点一下「测试连接」确认能通。'
      : '没填完 —— 接口地址和模型名是必填的。';
    await load();

$('#themeSeg').addEventListener('click', (e) => {
  const b = e.target.closest('[data-theme-pick]');
  if (b && typeof setThemePref === 'function') setThemePref(b.dataset.themePick);
});
if (typeof syncThemeUi === 'function') syncThemeUi();
  } catch (e) { $('#msg').textContent = '保存失败：' + e.message; }
});

$('#test').addEventListener('click', async () => {
  $('#msg').innerHTML = '正在用一张测试图调用模型 <span class="spin"></span>';
  try {
    const r = await API.post('/api/vision/test', {});
    if (r.ok) {
      const s = r.sample || {};
      $('#msg').innerHTML = `通了。它把测试图识别成了
        <b>${esc(s.slot || '')} / ${esc(s.category || '')}</b>
        （正式度 ${s.formality}，厚度 ${thickWord(s.thickness)}，${s.temp_min}~${s.temp_max}℃）。
        可以去「录入」页试真照片了。`;
    } else {
      $('#msg').innerHTML = `<span style="color:var(--red)">失败：${esc(r.error)}</span>`;
    }
  } catch (e) { $('#msg').innerHTML = `<span style="color:var(--red)">失败：${esc(e.message)}</span>`; }
});

$('#off').addEventListener('click', async () => {
  cfg = await API.post('/api/vision/config', { enabled: false });
  $('#msg').textContent = '已关闭。录入退回「点一下槽位」模式，其他不受影响。';
  await load();

$('#themeSeg').addEventListener('click', (e) => {
  const b = e.target.closest('[data-theme-pick]');
  if (b && typeof setThemePref === 'function') setThemePref(b.dataset.themePick);
});
if (typeof syncThemeUi === 'function') syncThemeUi();
});

/* ══════════════ 体感舒适温度（26℃穿衣法则）══════════════ */

/* 上衣能垫掉的最高保暖值 —— 和 `Closet.max_top_warmth()` 同一个口径：
   max(内搭，排除"只能单穿") + max(中间层) + max(外层)。
   在前端算一遍是为了让用户**立刻看到"改这个数会怎样"**，不用等后端跑一遍。 */
function maxTopWarmth(its) {
  const best = (slot, skipSolo) => {
    let m = 0;
    for (const it of its) {
      if (it.slot !== slot) continue;
      if (skipSolo && (it.tags || '').includes('solo_only')) continue;
      m = Math.max(m, Number(it.warmth) || 0);
    }
    return m;
  };
  return best('L1', true) + best('L2', false) + best('L3', false);
}

function paintComfort(comfort, topWarmth) {
  const c = Number(comfort);
  $('#comfortV').textContent = c;
  $('#comfort').value = c;
  if (!topWarmth) { $('#comfortNote').textContent = '还没录上衣'; return; }
  const limit = c - topWarmth;
  $('#comfortNote').innerHTML =
    `<b>${limit.toFixed(1)}℃</b> 以上 —— 上装叠满能垫 ${topWarmth}℃`;
}

function paintPersonalPrefs(prefsObj) {
  let cm = prefsObj && prefsObj.commute;
  if (cm === 'ride') cm = 'ebike';
  if (cm !== 'ebike' && cm !== 'bike' && cm !== 'drive') cm = 'ebike';
  const seg = $('#prefCommuteSeg');
  if (seg && typeof seg.querySelectorAll === 'function') {
    seg.querySelectorAll('[data-pref-commute]').forEach(b => {
      if (b.classList) b.classList.toggle('on', b.dataset.prefCommute === cm);
    });
  }
  const th = $('#prefThermal');
  if (th) th.checked = !!(prefsObj && prefsObj.thermal_underlayer);
  const dr = $('#prefDryer');
  if (dr) dr.checked = !!(prefsObj && prefsObj.dryer_auto_clear);
}

async function savePersonalPref(patch, msg) {
  try {
    const r = await API.post('/api/prefs', patch);
    paintPersonalPrefs(r.prefs);
    $('#comfortMsg').textContent = msg || '已生效 —— 今日推荐和计划页立刻按新口径算。';
  } catch (e) {
    $('#comfortMsg').innerHTML = `<span style="color:var(--red)">保存失败：${esc(e.message)}</span>`;
  }
}

async function loadComfort() {
  const [p, items] = await Promise.all([
    API.get('/api/prefs'),
    API.get('/api/items?stage=owned'),
  ]);
  const topWarmth = maxTopWarmth(items);
  $('#comfort').min = p.range[0];
  $('#comfort').max = p.range[1];
  paintComfort(p.prefs.comfort, topWarmth);
  paintPersonalPrefs(p.prefs);
  $('#comfort').addEventListener('input', () => paintComfort($('#comfort').value, topWarmth));
  $('#comfort').addEventListener('change', () => saveComfort(topWarmth));
  document.querySelectorAll('[data-comfort]').forEach(b => {
    b.addEventListener('click', () => {
      paintComfort(b.dataset.comfort, topWarmth);
      saveComfort(topWarmth);
    });
  });

  const cseg = $('#prefCommuteSeg');
  if (cseg) {
    cseg.addEventListener('click', (e) => {
      const b = e.target.closest('[data-pref-commute]');
      if (!b) return;
      savePersonalPref({ commute: b.dataset.prefCommute }, '默认通勤方式已更新。');
    });
  }
  const th = $('#prefThermal');
  if (th) {
    th.addEventListener('change', () => {
      savePersonalPref({ thermal_underlayer: !!th.checked }, '秋裤放宽设置已更新。');
    });
  }
  const dr = $('#prefDryer');
  if (dr) {
    dr.addEventListener('change', () => {
      savePersonalPref({ dryer_auto_clear: !!dr.checked }, '洗衣篮烘干机模式已更新。');
    });
  }
}

async function saveComfort(topWarmth) {
  try {
    const r = await API.post('/api/prefs', { comfort: Number($('#comfort').value) });
    paintComfort(r.prefs.comfort, topWarmth);
    $('#comfortMsg').textContent = '已生效 —— 今日推荐和计划页立刻按新口径算。';
  } catch (e) {
    // 绝不静默失败：改了没生效却不说，用户会以为按钮坏了
    $('#comfortMsg').innerHTML = `<span style="color:var(--red)">保存失败：${esc(e.message)}</span>`;
  }
}

loadComfort().catch(e => {
  $('#comfortMsg').innerHTML = `<span style="color:var(--red)">读不到设置：${esc(e.message)}</span>`;
});

load();

$('#themeSeg').addEventListener('click', (e) => {
  const b = e.target.closest('[data-theme-pick]');
  if (b && typeof setThemePref === 'function') setThemePref(b.dataset.themePick);
});
if (typeof syncThemeUi === 'function') syncThemeUi();

/* ═══ 数据与维护（云端状态 + 冗余清理）═══ */
(function initMaintenance() {
  try {
    const statusEl = document.querySelector('#studioStatus');
    const msgEl = document.querySelector('#cleanupMsg');
    const checkBtn = document.querySelector('#checkCleanup');
    const runBtn = document.querySelector('#runCleanup');
    if (!statusEl || !checkBtn || !runBtn || typeof API === 'undefined') return;

    API.get('/api/studio/status').then(st => {
      const gateText = st.gate_enabled ? '已开启口令保护' : '免密（本机模式）';
      const modelText = st.ready
        ? '抠图模型已就绪'
        : (st.downloading ? '抠图模型后台下载中' : '抠图模型未就绪（首次使用时自动下载）');
      statusEl.textContent = `状态后端：SQLite 单库 · 访问模式：${gateText} · ${modelText}`;
    }).catch(e => {
      statusEl.textContent = '状态读取跳过：' + (e && e.message ? e.message : e);
    });

    const fmtMb = b => (Number(b || 0) / 1048576).toFixed(2) + ' MB';

    checkBtn.addEventListener('click', async () => {
      checkBtn.disabled = true;
      runBtn.hidden = true;
      msgEl.textContent = '正在扫描孤儿预览图与过期临时搭配…';
      try {
        const res = await API.post('/api/maintenance/cleanup', {
          dry_run: true,
          keep_days: 1,
          min_image_age_seconds: 3600,
        });
        const imgCount = (res.images && res.images.orphan_count) || 0;
        const imgBytes = (res.images && res.images.orphan_bytes) || 0;
        const outCount = (res.outfits && res.outfits.stale_outfits) || 0;
        if (!imgCount && !outCount) {
          msgEl.textContent = '目前很干净，没有可清理的孤儿图片或临时搭配。';
        } else {
          msgEl.textContent =
            `发现 ${imgCount} 个过期预览图（约 ${fmtMb(imgBytes)}）和 ${outCount} 条无反馈临时搭配。`;
          runBtn.hidden = false;
        }
      } catch (e) {
        msgEl.textContent = '检查失败：' + (e && e.message ? e.message : e);
      } finally {
        checkBtn.disabled = false;
      }
    });

    runBtn.addEventListener('click', async () => {
      runBtn.disabled = true;
      try {
        const res = await API.post('/api/maintenance/cleanup', {
          dry_run: false,
          keep_days: 1,
          min_image_age_seconds: 3600,
        });
        const delImg = (res.images && res.images.deleted_count) || 0;
        const freed = (res.images && res.images.freed_bytes) || 0;
        const delOut = (res.outfits && res.outfits.deleted_outfits) || 0;
        runBtn.hidden = true;
        const summary = `已清理 ${delImg} 个孤儿图片（释放 ${fmtMb(freed)}）和 ${delOut} 条临时搭配`;
        msgEl.textContent = summary;
        if (typeof toast === 'function') toast(summary);
      } catch (e) {
        msgEl.textContent = '清理失败：' + (e && e.message ? e.message : e);
      } finally {
        runBtn.disabled = false;
      }
    });
  } catch (e) {
    if (window.console && console.warn) console.warn('维护卡片跳过：', e);
  }
})();

/* 界面版本号 —— 给"你说改好了、可我刷新了还是一样"这类争执一个**可读的裁判**。
   排查时只要用户报一个数字，就能立刻区分：
     · 报的是旧号 → 他手上是缓存的旧页面（不是改动没生效）
     · 报的是新号 → 页面确实是新版，问题在别处

   ⚠️ 版本号**从 app.css 的 ?v= 里读**，绝不手写。
   手写的话迟早会忘了同步 —— 那这东西就从"自证工具"变成"撒谎工具"，
   比没有更糟。 */
(function showUiVersion() {
  const href = (document.querySelector('link[href*="app.css"]') || {}).href || '';
  const m = href.match(/[?&]v=(\d+)/);
  const wrap = document.querySelector('.wrap');
  if (!wrap) return;
  const d = document.createElement('div');
  d.className = 'note';
  d.id = 'uiVer';
  d.style.cssText = 'text-align:center;color:var(--text3);font-size:11.5px;padding:20px 0 10px';
  d.textContent = m ? `界面版本 v${m[1]}` : '界面版本 未知';
  wrap.appendChild(d);
})();

/* 手机显示自检 —— 给「你手机上到底是页面问题，还是浏览器在强行变暗」做裁判。
   用户实拍反馈过「手机上打开整页是黑的、连底栏的计划/套装都看不到」，
   而那既可能是我们的配色问题，也可能是**浏览器/系统的强制暗化**
   （Chrome Auto Dark、安卓 WebView ForceDark、Alook 这类浏览器的夜间模式）——
   后者**绕过所有 CSS**，页面自身无法阻止。实测数据：
   强制暗化把底栏文字与背景的对比度从 15.6:1 直接压到 **1.01:1**，字彻底消失。

   ⚠️ 这里三块色标**颜色写死**，刻意不引用 CSS 变量 ——
   它的全部意义就是"一个不依赖任何样式的独立参照物"。
   如果连它都发暗，那问题百分之百在页面之外。 */
(function showDisplayCheck() {
  /* ⚠️ 整块包 try/catch，而且**不是**为了"优雅"：
     这是锦上添花的自检块，但它后面紧跟 `tabs()` 注入底栏那句脚本 ——
     一旦这里抛异常，用户看到的是**底部导航整条消失**，
     而原因跟导航毫无关系，排查会像大海捞针。
     （2026-09-27 就被 checkform 的 DOM 桩当场抓出来：桩里没有 matchMedia。）
     `matchMedia` 也按"可能不存在"处理，测不出就明说测不出，不编。 */
  try {
    const wrap = document.querySelector('.wrap');
    if (!wrap) return;

    // ⚠️ 这三块**必须写死十六进制**，不能换成 var(--bg) / var(--surface) ——
    // 它们的作用就是"照妖镜"：看浏览器有没有在页面上做强制暗化。
    // 一旦跟着主题变量走，被暗化的颜色和正常的颜色就分不清了。
    // 所以取纯白 / 纯黑这种**任何主题下都该长这样**的绝对参照。
    const swatches = [
      ['#ffffff', '纯白', '不许发灰'],
      ['#f5f6f8', '浅底', '浅色主题底'],
      ['#000000', '纯黑', '不许发亮'],
    ].map(([hex, name, desc]) =>
      '<div style="flex:1;text-align:center">' +
        '<div style="height:50px;border:1px solid #bcaf9b;background:' + hex + '"></div>' +
        '<div style="font-size:10.5px;color:var(--text3);margin-top:6px;line-height:1.5">' +
          name + '<br>' + desc + '</div>' +
      '</div>').join('');

    const pref = (typeof getThemePref === 'function') ? getThemePref() : 'auto';
    const eff = (typeof effectiveTheme === 'function') ? effectiveTheme() : 'light';
    const cs = getComputedStyle(document.documentElement).colorScheme;
    const bodyBg = getComputedStyle(document.body).backgroundColor;

    const box = document.createElement('div');
    box.className = 'card';
    box.style.marginTop = '14px';
    box.innerHTML =
      '<h2>显示自检</h2>' +
      '<div style="display:flex;gap:10px">' + swatches + '</div>';
    const info = document.createElement('div');
    info.id = 'dcheckInfo';
    info.style.cssText = 'font-size:11.5px;color:var(--text3);margin-top:14px;line-height:1.9;white-space:pre-wrap';
    info.textContent =
      '当前主题：' + (eff === 'dark' ? '深色' : '浅色') + (pref === 'auto' ? '（跟随系统）' : '（手动指定）') + '\n' +
      'color-scheme ：' + cs + '\n' +
      '页面底实测色：' + bodyBg;
    box.appendChild(info);
    wrap.appendChild(box);
  } catch (e) {
    if (window.console && console.warn) console.warn('手机显示自检块跳过：', e);
  }
})();
