const $ = s => document.querySelector(s);
let meta = null;
let lastStats = null;
let depFilter = 'all';

const T_MIN = -8, T_MAX = 36;

function paintTemp() {
  const t = Number($('#temp').value);
  if (!Number.isFinite(t)) return;
  $('#tempv').textContent = t + '℃';
  $('#tminus').disabled = t <= T_MIN;
  $('#tplus').disabled = t >= T_MAX;
}

function setCheckupTemp(t, manual) {
  const v = Math.min(T_MAX, Math.max(T_MIN, Number(t)));
  if (!Number.isFinite(v)) return;
  $('#temp').value = v;
  paintTemp();
  if (manual) {
    const wn = $('#wxnote');
    if (wn) {
      wn.hidden = false;
      wn.textContent = `已手动切换为 ${v}℃ 体检`;
    }
  }
  refresh();
}

function nudgeTemp(d) {
  setCheckupTemp(Number($('#temp').value) + d, true);
}

function depThumb(it) {
  if (it.img_display) return `<img class="dep-thumb" src="${esc(it.img_display)}" alt="">`;
  return `<div class="dep-thumb ph">${esc(slotName(it.slot))}</div>`;
}

async function boot() {
  meta = await loadMeta();
  $('#occ').innerHTML = '<option value="">不限</option>' + option(meta.occasions, '');
  $('#tminus').addEventListener('click', () => nudgeTemp(-1));
  $('#tplus').addEventListener('click', () => nudgeTemp(1));
  $('#occ').addEventListener('change', refresh);

  const q = new URLSearchParams(typeof location !== 'undefined' ? location.search : '');
  const qt = Number(q.get('temp'));
  if (q.has('temp') && Number.isFinite(qt) && qt >= T_MIN && qt <= T_MAX) {
    $('#temp').value = qt;
  } else {
    try {
      const wx = await API.get('/api/weather?days=1');
      if (wx && wx.ok && wx.day && wx.day.temp != null) {
        $('#temp').value = wx.day.temp;
        const wn = $('#wxnote');
        if (wn) {
          const city = String(wx.label || wx.city || '').split(' · ')[0];
          wn.hidden = false;
          wn.textContent = `按今日天气（${city ? city + ' ' : ''}${wx.day.tmin}~${wx.day.tmax}℃）体检，可点 −/+ 看其他季节`;
        }
      }
    } catch (e) {}
  }
  paintTemp();

  document.addEventListener('click', async (e) => {
    const resetBtn = e.target.closest('#comfortReset');
    if (resetBtn) {
      e.preventDefault();
      try {
        await API.post('/api/feel/reset', {});
        await refresh();
      } catch (err) {
        $('#feel').insertAdjacentHTML('afterbegin',
          `<div class="note" style="color:var(--red)">没重置成功：${esc(err.message)}</div>`);
      }
      return;
    }

    const depTab = e.target.closest('[data-dep-tab]');
    if (depTab) {
      depFilter = depTab.dataset.depTab || 'all';
      if (lastStats) renderDeps(lastStats.dependencies);
      return;
    }

    const storeBtn = e.target.closest('[data-dep-store]');
    if (storeBtn) {
      const id = Number(storeBtn.dataset.depStore);
      storeBtn.disabled = true;
      try {
        await API.post('/api/items/status', { item_ids: [id], status: 'stored' });
        toast('已放入衣橱，不再参与今日推荐');
        await refresh();
      } catch (err) {
        storeBtn.disabled = false;
        toast('操作失败：' + (err && err.message ? err.message : err));
      }
      return;
    }

    const curveBtn = e.target.closest('[data-curve-temp]');
    if (curveBtn) {
      setCheckupTemp(Number(curveBtn.dataset.curveTemp), true);
      window.scrollTo({ top: 0, behavior: 'smooth' });
    }
  });

  try { renderLearn(await API.get('/api/today/stats')); }
  catch (e) { $('#learn').innerHTML = `<div class="muted">取不到反馈记录：${esc(e.message)}</div>`; }
  refresh();
}

async function refresh() {
  const temp = $('#temp').value, occ = $('#occ').value;
  paintTemp();
  const q = `temp=${temp}${occ ? '&occasion=' + encodeURIComponent(occ) : ''}`;
  try {
    const [stats, curve] = await Promise.all([
      API.get('/api/stats?' + q + '&detail=true'),
      API.get('/api/efficiency-curve' + (occ ? '?occasion=' + encodeURIComponent(occ) : '')),
    ]);
    lastStats = stats;
    renderHero(stats);
    renderDeps(stats.dependencies);
    renderGaps(stats.gaps || []);
    renderCurve(curve);
    renderInactive(stats.inactive || []);
    renderDisliked(stats.disliked || [], stats.dislike_threshold || 3);
    renderFeel(stats.feel_flags || [], stats.comfort);
    renderCpw(stats.cpw_ranking || []);
    $('#sub').textContent = stats.empty ? '' : `${stats.n_items} 件在穿`;
  } catch (e) {
    $('#hero').innerHTML = `<div class="verdict skip"><div class="text">${esc(e.message)}</div></div>`;
  }
}

function renderHero(s) {
  if (s.empty) {
    $('#hero').innerHTML = `<div class="empty">当前没有在穿单品<br><span class="muted">去「录入」加衣服，或从衣橱收纳区取出</span><br><br><a class="btn primary" href="/wardrobe">去管理衣橱</a></div>`;
    $('#deps').innerHTML = $('#gaps').innerHTML = $('#curve').innerHTML = $('#cpw').innerHTML = '<div class="muted">—</div>';
    return;
  }
  const d = Math.round((s.density || 0) * 100);
  const cls = d >= 60 ? 'good' : (d >= 30 ? 'warn' : 'bad');
  const f = s.capacity_factors || {};
  const cap = s.core_capacity || 0;
  const verdict = d >= 60
    ? '衣服互搭率很高，再添新衣边际提升有限。'
    : (d >= 30
      ? '有部分单品互相搭不上，可结合下方「依赖度」与「缺什么」调整。'
      : '超过一半的组合互相冲突，先看下面「可能不需要」和「还缺什么」。');
  const formula = (f.tops != null && cap)
    ? `<div class="metric wide">
         <div class="k">理论上限</div>
         <div class="v">${f.tops} 件上衣 × ${f.bottoms} 条下装 × ${f.shoes} 双鞋
           = <b>${cap}</b> 种可能</div>
         <div class="muted" style="font-size:12px;margin-top:3px">
           实际能搭出 <b>${s.n_cores}</b> 种（密度 ${d}%）</div>
       </div>`
    : '';
  $('#hero').innerHTML = `
    <h2>${s.temp}℃ 下的衣橱状态</h2>
    <div class="verdict ${cls === 'good' ? 'buy' : (cls === 'warn' ? 'warn' : 'skip')}">
      <div class="text">${verdict}</div>
    </div>
    <div class="metrics">
      <div class="metric"><div class="k">核心组合</div><div class="v">${s.n_cores}</div></div>
      <div class="metric"><div class="k">组合密度</div><div class="v ${cls}">${d}%</div></div>
      <div class="metric"><div class="k">叠穿变体</div><div class="v">${s.n_variants}</div></div>
      <div class="metric"><div class="k">在穿单品</div><div class="v">${s.n_items}</div></div>
      <div class="metric"><div class="k">平均套/件</div><div class="v">${s.efficiency}</div></div>
      <div class="metric"><div class="k">全年累计</div><div class="v">${s.total_all_season}</div></div>
      ${formula}
    </div>`;
}

function renderDeps(dep) {
  const el = $('#deps');
  if (!dep || !(dep.items || []).length) {
    el.innerHTML = '<div class="muted">暂无可分析单品。</div>';
    return;
  }
  const sum = dep.summary || {};
  const total = Math.max(1, sum.total || dep.items.length);
  const segs = [
    ['core', '离不了', sum.core || 0],
    ['regular', '常用主力', sum.regular || 0],
    ['standby', '今日暂歇', sum.standby || 0],
    ['replaceable', '可有可无', sum.replaceable || 0],
    ['unused', '基本闲置', sum.unused || 0],
    ['off_season', '非本季', sum.off_season || 0],
  ];
  const barHtml = `<div class="dep-bar">
    ${segs.filter(([, , n]) => n > 0).map(([k, lb, n]) =>
      `<div class="dep-seg ${k}" style="width:${(n / total * 100).toFixed(1)}%" title="${lb} ${n} 件"></div>`
    ).join('')}
  </div>`;
  const legendHtml = `<div class="dep-legend">
    ${segs.filter(([, , n]) => n > 0).map(([k, lb, n]) =>
      `<span><i class="dep-dot ${k}"></i>${lb} <b>${n}</b></span>`
    ).join('')}
  </div>`;

  const trimCount = (sum.replaceable || 0) + (sum.unused || 0);
  const tabs = [
    ['all', `全部 (${dep.items.length})`],
    ['core', `离不了 (${sum.core || 0})`],
    ['regular', `常用主力 (${sum.regular || 0})`],
    ['standby', `今日暂歇 (${sum.standby || 0})`],
    ['trim', `可能不需要 (${trimCount})`],
    ['off_season', `非本季 (${sum.off_season || 0})`],
  ];

  const list = dep.items.filter(it => {
    if (depFilter === 'all') return true;
    if (depFilter === 'trim') return it.tier === 'replaceable' || it.tier === 'unused';
    return it.tier === depFilter;
  });

  const scoreOf = x => Math.max(x.cur_pct || 0, x.var_pct || 0);
  const maxPct = Math.max(...dep.items.map(scoreOf), 1);
  const tagCls = t => t === 'core' ? 'ok' : (t === 'unused' ? 'bad' : ((t === 'replaceable' || t === 'standby') ? 'warn' : (t === 'regular' ? 'info' : '')));

  el.innerHTML = `
    ${barHtml}
    ${legendHtml}
    <div class="anchor-tabs" style="padding:0 0 10px;border-bottom:0">
      ${tabs.map(([k, lb]) => `<button type="button" class="${depFilter === k ? 'on' : ''}" data-dep-tab="${k}">${lb}</button>`).join('')}
    </div>
    ${list.length ? list.map(it => {
      const sc = scoreOf(it);
      const w = sc > 0 ? Math.max(8, (sc / maxPct) * 100) : 4;
      const canStore = !!it.suggest_store;
      const showMeter = it.tier !== 'off_season' && it.tier !== 'standby';
      return `<div class="dep-row">
        ${depThumb(it)}
        <div class="dep-body">
          <div class="dep-top">
            <span class="dep-nm">${colorDot(it.color_hex)}${esc(it.name)}</span>
            <span class="tag ${tagCls(it.tier)}">${esc(it.tier_label)}</span>
            <span class="muted" style="font-size:11.5px">${esc(slotName(it.slot))}</span>
          </div>
          <div class="dep-why">${esc(it.reason)}</div>
          ${showMeter ? `<div class="dep-meter ${it.tier}"><i style="width:${w.toFixed(1)}%"></i></div>` : ''}
        </div>
        ${canStore ? `<button type="button" class="btn sm dep-act" style="border-radius:var(--pill)" data-dep-store="${it.id}">放入衣橱</button>` : ''}
      </div>`;
    }).join('') : '<div class="muted" style="padding:8px 0">这一档目前没有衣服。</div>'}`;
}

function renderGaps(gaps) {
  const el = $('#gaps');
  if (!gaps || !gaps.length) {
    el.innerHTML = `<div class="tag ok">各温区与部位均衡，暂无明显缺口</div>`;
    return;
  }
  const sevLabel = { high: ['急缺', 'bad'], medium: ['偏少', 'warn'], low: ['可补强', 'info'] };
  el.innerHTML = gaps.map(g => {
    const [lb, cls] = sevLabel[g.severity] || ['提示', ''];
    return `<div class="gap-card ${esc(g.severity || '')}">
      <div class="gap-head">
        <span class="tag ${cls}">${lb}</span>
        <span>${esc(g.title)}</span>
        ${g.slot ? `<span class="tag">${esc(slotName(g.slot))}</span>` : ''}
      </div>
      <div class="gap-desc">${esc(g.detail)}</div>
    </div>`;
  }).join('') + `<div class="row" style="margin-top:10px"><a class="btn sm" style="border-radius:var(--pill)" href="/prebuy">去试穿间模拟补货 ›</a></div>`;
}

function renderCurve(rows) {
  if (!rows.length) { $('#curve').innerHTML = '<div class="muted">—</div>'; return; }
  const curT = Number($('#temp').value);
  const max = Math.max(...rows.map(r => r.n_outfits), 1);
  $('#curve').innerHTML = rows.map(r => `
    <button type="button" class="curve-btn${Math.abs(curT - r.temp) <= 2 ? ' on' : ''}" data-curve-temp="${r.temp}">
      <div style="display:flex;justify-content:space-between;font-size:13px">
        <span><b>${r.temp}℃</b> <span class="muted">${r.layers} 层</span></span>
        <span><b>${r.n_outfits}</b> 套 <span class="muted">· 密度 ${Math.round((r.density || 0) * 100)}%</span></span>
      </div>
      <div class="bar"><i style="width:${(r.n_outfits / max * 100).toFixed(1)}%"></i></div>
    </button>`).join('') + `<div class="note">点某一行可直接切到对应温度</div>`;
}

function renderInactive(rows) {
  if (!rows || !rows.length) {
    $('#inactive').innerHTML = '<div class="tag ok">这个温度下每件都能穿</div>';
    return;
  }
  const head = rows.slice(0, 8);
  $('#inactive').innerHTML = head.map(it => `
    <div class="partner">
      ${depThumb(it)}
      <div class="nm">${colorDot(it.color_hex)}${esc(it.name)}</div>
      <div class="cnt">${it.temp_min}~${it.temp_max}℃</div>
    </div>`).join('') +
    (rows.length > head.length ? `<div class="note">还有 ${rows.length - head.length} 件…</div>` : '');
}

function renderDisliked(rows, threshold) {
  const card = $('#dislikeCard');
  if (!card) return;
  if (!rows || !rows.length) { card.hidden = true; return; }
  card.hidden = false;
  $('#disliked').innerHTML = rows.slice(0, 10).map(r => {
    const hot = r.reject_count >= threshold;
    const dn = r.delta_n > 0
      ? `<span class="tag warn">少 ${r.delta_n} 套</span>`
      : `<span class="tag ok">不减组合</span>`;
    return `<div class="partner${hot ? ' revive' : ''}">
      <div class="nm">${esc(r.name)}
        <div class="muted" style="font-size:12px">${esc(slotName(r.slot))} · 不喜欢 ${r.reject_count} 次</div>
      </div>
      <div class="cnt">${dn}</div>
    </div>`;
  }).join('');
}

function renderFeel(flags, comfort) {
  const card = $('#feelCard');
  if (!card) return;
  card.hidden = false;
  const c = (comfort == null) ? null : Number(comfort);
  const head = c == null ? '' : `
    <div class="partner">
      <div class="nm">当前舒适线 <b>${c.toFixed(1)}℃</b></div>
      <div class="cnt"><button class="btn sm" style="border-radius:var(--pill)" id="comfortReset">恢复默认 22℃</button></div>
    </div>`;

  const rows = (flags || []).map(r => {
    const cold = r.cold || 0, hot = r.hot || 0;
    const dir = cold >= hot ? `${cold} 次偏冷` : `${hot} 次偏热`;
    const guess = cold >= hot ? '可能偏薄' : '可能偏暖';
    return `<div class="partner">
      <div class="nm">${esc(r.name)}
        <div class="muted" style="font-size:12px">${esc(slotName(r.slot))} · ${dir}</div>
      </div>
      <div class="cnt"><span class="tag warn">${guess}</span></div>
    </div>`;
  }).join('');

  $('#feel').innerHTML = head + (rows || `<div class="note" style="margin-top:6px">暂无体感校准线索</div>`);
}

function renderLearn(s) {
  const el = $('#learn');
  if (!s || !s.total) {
    el.innerHTML = '<div class="muted">暂无反馈记录</div>';
    return;
  }
  const g = s.gestures || {};
  el.innerHTML = `
    <div class="metrics">
      <div class="metric"><div class="k">就穿这套</div><div class="v">${g.auto_worn || 0}</div></div>
      <div class="metric"><div class="k">跳过</div><div class="v">${g.skipped || 0}</div></div>
      <div class="metric"><div class="k">不喜欢</div><div class="v">${g.rejected || 0}</div></div>
    </div>
    ${(s.down && s.down.length) ? `<h3>在降权的单品</h3>
      ${s.down.map(d => `<div class="partner"><div class="nm">${esc(d.name)}</div>
        <div class="cnt" style="color:var(--red)">${d.posterior}</div></div>`).join('')}` : ''}
    ${(s.conflicts && s.conflicts.length) ? `<h3>发现不搭的组合</h3>
      ${s.conflicts.map(c => `<div class="partner"><div class="nm">${esc(c.a)} ＋ ${esc(c.b)}</div>
        <div class="cnt" style="color:var(--red)">冲突</div></div>`).join('')}` : ''}`;
}

function renderCpw(rows) {
  const withPrice = rows.filter(r => r.price);
  if (!withPrice.length) {
    $('#cpw').innerHTML = '<div class="muted">暂无填入购入价的单品</div>';
    return;
  }
  $('#cpw').innerHTML = withPrice.slice(0, 12).map(r => {
    const bad = r.cpw != null && r.cpw > 100;
    return `<div class="partner">
      <div class="nm">${esc(r.name)}
        <div class="muted" style="font-size:12px">穿 ${r.wear_count} 次 · 可搭 ${r.participations} 套</div>
      </div>
      <div class="cnt" style="${bad ? 'color:var(--red)' : ''}">${r.cpw == null ? '—' : '¥' + r.cpw + '/次'}</div>
    </div>`;
  }).join('');
}

boot();
