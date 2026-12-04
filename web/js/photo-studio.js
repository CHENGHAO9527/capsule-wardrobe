/* Shared editor. Previews never update records until explicitly accepted. */
window.PhotoStudio = {
  async upload(file) {
    const form = new FormData();
    form.append('file', file);
    const response = await fetch('/api/upload', { method: 'POST', body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || '上传失败');
    return data;
  },

  retake(onSave) {
    if (this.retakeBusy || document.querySelector('#photoStudio')) return;
    const input = document.createElement('input');
    input.type = 'file';
    input.accept = 'image/*';
    input.setAttribute('capture', 'environment');
    input.hidden = true;
    input.oncancel = () => input.remove();
    input.onchange = async () => {
      const file = input.files[0];
      input.remove();
      if (!file || this.retakeBusy) return;
      this.retakeBusy = true;
      toast('正在整理新照片…');
      try {
        const item = await this.upload(file);
        this.open(item, onSave, true);
      } catch (error) {
        toast('重拍失败：' + error.message);
      } finally {
        this.retakeBusy = false;
      }
    };
    document.body.append(input);
    input.click();
  },

  open(item, onSave, replacement = false) {
    if (!item.img_raw) { toast('这件衣服没有原图，请重新上传'); return; }
    if (document.querySelector('#photoStudio')) return;
    const dialog = document.createElement('dialog');
    dialog.id = 'photoStudio';
    dialog.innerHTML = `
      <form method="dialog" class="photo-head"><div><b>${replacement ? '重拍预览' : '整理衣服图片'}</b><small>${replacement ? '确认后更新单品照片' : '原图保留，满意后再使用'}</small></div><button class="btn sm" value="cancel">关闭</button></form>
      <div class="photo-columns">
        <section><h3>① 在原图上拖动，框出完整衣服</h3><canvas aria-label="拖动框选衣服区域"></canvas><p class="muted">也可以调整下方边界（百分比）；框选会保留区域内所有内容。</p>
          <div class="photo-bounds">${['左','上','右','下'].map((label,i)=>`<label>${label}<input type="number" min="0" max="100" step="0.1" data-bound="${i}" value="${i<2?0:100}"></label>`).join('')}</div>
          <button type="button" class="btn sm" data-action="auto">自动裁截图</button> <button type="button" class="btn sm" data-action="full">保留完整原图</button>
        </section>
        <section><h3>② 对照展示效果</h3><img class="photo-result" alt="整理后的展示预览"><p role="status" class="photo-message"></p>
          <label>图片风格<select class="photo-background"><option value="studio">统一暖灰背景</option><option value="keep">保留原背景</option><option value="plain">整理纯色背景</option><option value="cutout">手动框选后尝试抠图</option></select></label>
          <label>四周留白 <input class="photo-padding" type="range" min="2" max="20" value="8"><output>8%</output></label>
          <p class="muted">淘宝主图和自己拍的照片都可以统一风格。如果抠进了模特或杂物，可先框选单品，再生成预览。</p>
        </section>
      </div>
      <div class="photo-footer"><button type="button" class="btn" data-action="preview">生成预览</button><button type="button" class="btn primary" data-action="save" disabled>满意，使用这张</button></div>`;
    document.body.append(dialog);
    let crop = null, preview = replacement ? item : null, busy = false, revision = 0;
    const canvas = dialog.querySelector('canvas'), context = canvas.getContext('2d');
    const result = dialog.querySelector('.photo-result');
    const message = dialog.querySelector('.photo-message');
    const save = dialog.querySelector('[data-action="save"]');
    const previewButton = dialog.querySelector('[data-action="preview"]');
    const bounds = [...dialog.querySelectorAll('[data-bound]')];
    const background = dialog.querySelector('.photo-background');
    const padding = dialog.querySelector('.photo-padding');
    if (replacement) {
      background.value = item.photo_status === 'studio' ? 'studio' : 'keep';
      if (item.photo_status !== 'studio') {
        padding.value = 2;
        dialog.querySelector('output').value = '2%';
      }
      message.textContent = item.photo_status === 'studio'
        ? '请对照新原图，检查衣服轮廓、印花和颜色。'
        : '自动抠图未成功，已保留新照片的背景。可调整框选后重新生成。';
      result.onload = () => { if (preview === item && !busy) save.disabled = false; };
    } else message.textContent = item.img_display?.endsWith('_ai_display.webp')
      ? '右侧为 AI 重建展示图，原图在左侧。原图中看不清或被遮挡的细节可能与实物不同。'
      : '右侧是当前图片。调整后生成预览，确认满意才会替换。';
    result.src = item.img_display || item.img_raw;
    const original = new Image();
    const draw = () => {
      if (!original.naturalWidth) return;
      context.clearRect(0,0,canvas.width,canvas.height);
      context.drawImage(original,0,0,canvas.width,canvas.height);
      if (crop) {
        const [l,t,r,b] = crop;
        context.fillStyle = '#0008';
        context.fillRect(0,0,canvas.width,t*canvas.height);
        context.fillRect(0,b*canvas.height,canvas.width,(1-b)*canvas.height);
        context.fillRect(0,t*canvas.height,l*canvas.width,(b-t)*canvas.height);
        context.fillRect(r*canvas.width,t*canvas.height,(1-r)*canvas.width,(b-t)*canvas.height);
        context.strokeStyle = '#d99335'; context.lineWidth = 3;
        context.strokeRect(l*canvas.width,t*canvas.height,(r-l)*canvas.width,(b-t)*canvas.height);
      }
    };
    const dirty = () => { revision++; preview=null; save.disabled=true; message.textContent='设置已修改，请生成新预览。'; };
    const sync = () => { (crop || [0,0,1,1]).forEach((v,i)=>bounds[i].value=(v*100).toFixed(1)); draw(); };
    original.onload = () => {
      canvas.width = Math.min(700,original.naturalWidth);
      canvas.height = Math.round(original.naturalHeight*canvas.width/original.naturalWidth);
      draw();
    };
    original.onerror = () => {message.textContent='原图加载失败，请检查文件是否存在。'; previewButton.disabled=true;};
    original.src = item.img_raw;
    let start = null;
    const position = e => { const r=canvas.getBoundingClientRect(); return [Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))]; };
    canvas.onpointerdown = e => {
      if (busy || !original.naturalWidth) return;
      e.preventDefault(); start=position(e); canvas.setPointerCapture(e.pointerId); dirty();
    };
    canvas.onpointermove = e => {
      if (!start) return;
      const end=position(e);
      crop=[Math.min(start[0],end[0]),Math.min(start[1],end[1]),Math.max(start[0],end[0]),Math.max(start[1],end[1])]; sync();
    };
    const endDrag = () => { if (!start) return; start=null; if (!crop || crop[2]-crop[0]<0.01 || crop[3]-crop[1]<0.01) crop=null; sync(); };
    canvas.onpointerup=endDrag; canvas.onpointercancel=endDrag;
    bounds.forEach(input=>{input.oninput=input.onchange=()=>{crop=bounds.map(x=>Number(x.value)/100); dirty(); draw();};});
    background.onchange=dirty;
    padding.oninput=()=>{dialog.querySelector('output').value=padding.value+'%'; dirty();};
    dialog.querySelector('[data-action="auto"]').onclick=()=>{crop=null; dirty();sync();};
    dialog.querySelector('[data-action="full"]').onclick=()=>{crop=[0,0,1,1]; background.value='keep';dirty();sync();};
    previewButton.onclick=async()=>{
      if(busy) return;
      const entered = bounds.map(x=>Number(x.value)/100);
      if (entered.some((value,i)=>value!==[0,0,1,1][i])) crop=entered;
      draw();
      busy=true; previewButton.disabled=true; save.disabled=true;
      const requested=revision;
      message.textContent='正在整理图片…';
      try {
        const data=await API.post('/api/photos/prepare',{img_raw:item.img_raw,crop,background:background.value,padding:Number(padding.value)/100});
        if (!dialog.isConnected || requested!==revision) return;
        preview=data; result.src=data.img_display; message.textContent=data.message; save.disabled=false;
      } catch(error) {message.textContent='处理失败：'+error.message;}
      finally {busy=false; previewButton.disabled=false;}
    };
    save.onclick=async()=>{
      if (!preview || busy) return;
      busy=true; save.disabled=true; previewButton.disabled=true;
      const payload={img_display:preview.img_display,img_llm:preview.img_llm,img_mask:preview.img_mask};
      if (replacement) payload.img_raw = item.img_raw;
      try {await onSave(payload); dialog.close(); toast(replacement ? '已换成重拍照片' : '图片已更新，原图已保留');}
      catch(error){message.textContent='保存失败：'+error.message;save.disabled=false;}
      finally{busy=false;previewButton.disabled=false;}
    };
    dialog.oncancel=e=>{if(busy)e.preventDefault();};
    dialog.querySelector('form').onsubmit=e=>{if(busy)e.preventDefault();};
    dialog.onclose=()=>dialog.remove();
    dialog.showModal();
  }
};
