export default function ({parentElement, data, setTriggerValue}) {
  const root = parentElement.querySelector('.crop-editor');
  const stage = root.querySelector('.crop-stage');
  const image = root.querySelector('img');
  const toolbar = root.querySelector('.crop-toolbar');
  const hint = root.querySelector('.crop-hint');
  image.src = data.image;
  image.alt = 'Source video frame with draggable crop regions';
  let active = data.regions.some(region => region.id === root.dataset.active)
    ? root.dataset.active : data.regions[0].id;
  let drag = null;
  const boxes = new Map();
  const regions = new Map(data.regions.map(r => [r.id, {...r}]));
  toolbar.replaceChildren();
  stage.querySelectorAll('.crop-box').forEach(box => box.remove());

  function paint() {
    for (const [id, region] of regions) {
      const box = boxes.get(id);
      box.classList.toggle('active', id === active);
      box.style.left = `${region.x/data.width*100}%`;
      box.style.top = `${region.y/data.height*100}%`;
      box.style.width = `${region.width/data.width*100}%`;
      box.style.height = `${region.height/data.height*100}%`;
      box.style.setProperty('--crop-color', region.color);
    }
    toolbar.querySelectorAll('button').forEach(button => {
      button.setAttribute('aria-pressed', String(button.dataset.region === active));
    });
  }
  function select(id) { active = id; root.dataset.active = id; paint(); }
  function point(event) {
    const bounds = stage.getBoundingClientRect();
    return {x: (event.clientX-bounds.left)*data.width/bounds.width,
            y: (event.clientY-bounds.top)*data.height/bounds.height};
  }
  const clamp = (n, low, high) => Math.max(low, Math.min(high, n));
  function finish(event, cancelled=false) {
    if (!drag || event.pointerId !== drag.pointer) return;
    const current = regions.get(drag.id);
    const saved = drag;
    drag = null;
    if (cancelled) {
      regions.set(saved.id, saved.original);
      paint();
      return;
    }
    const changed = ['x','y','width','height'].some(key => Math.abs(current[key]-saved.original[key]) > 0.01);
    if (changed) {
      hint.textContent = 'Updating crop preview…';
      setTriggerValue('edit', {revision: data.revision, region: saved.id,
        operation: saved.handle ? 'resize' : 'move',
        x: current.x, y: current.y, width: current.width, height: current.height});
    }
  }
  for (const [id, region] of regions) {
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = region.label;
    button.dataset.region = id;
    button.onclick = () => select(id);
    toolbar.appendChild(button);
    const box = document.createElement('div');
    box.className = 'crop-box';
    box.dataset.cropId = id;
    box.tabIndex = 0;
    box.setAttribute('role', 'group');
    box.setAttribute('aria-label', `${region.label} crop: drag to move, use corners to resize`);
    const label = document.createElement('span');
    label.className = 'crop-label';
    label.textContent = region.label;
    box.appendChild(label);
    for (const corner of ['nw','ne','sw','se']) {
      const handle = document.createElement('span');
      handle.className = `crop-handle ${corner}`;
      handle.dataset.corner = corner;
      box.appendChild(handle);
    }
    box.onpointerdown = event => {
      if (id !== active || event.button !== 0) return;
      event.preventDefault();
      const handle = event.target.dataset.corner || null;
      drag = {id, pointer: event.pointerId, handle, start: point(event), original: {...regions.get(id)}};
      box.setPointerCapture(event.pointerId);
    };
    box.onpointermove = event => {
      if (!drag || event.pointerId !== drag.pointer || drag.id !== id) return;
      const p = point(event), original = drag.original;
      let next;
      if (!drag.handle) {
        next = {...original,
          x: clamp(original.x+p.x-drag.start.x, 0, data.width-original.width),
          y: clamp(original.y+p.y-drag.start.y, 0, data.height-original.height)};
      } else {
        const east = drag.handle.includes('e'), south = drag.handle.includes('s');
        const anchorX = east ? original.x : original.x+original.width;
        const anchorY = south ? original.y : original.y+original.height;
        const sx = east ? 1 : -1, sy = south ? 1 : -1;
        // Project pointer motion onto the locked aspect ratio, anchored at the opposite corner.
        const dx = sx*(p.x-anchorX), dy = sy*(p.y-anchorY);
        const aspect = original.aspect;
        const projected = (dx + dy/aspect)/(1+1/(aspect*aspect));
        const maxWidth = Math.min(east ? data.width-anchorX : anchorX,
                                 (south ? data.height-anchorY : anchorY)*aspect);
        const minWidth = Math.min(maxWidth, Math.max(data.width*0.02, data.height*0.02*aspect, 2, 2*aspect));
        const width = clamp(projected, minWidth, maxWidth), height = width/aspect;
        next = {...original, x: east ? anchorX : anchorX-width,
          y: south ? anchorY : anchorY-height, width, height};
      }
      regions.set(id, next);
      paint();
    };
    box.onpointerup = event => finish(event);
    box.onpointercancel = event => finish(event, true);
    box.onlostpointercapture = event => finish(event, true);
    stage.appendChild(box);
    boxes.set(id, box);
  }
  paint();
  hint.textContent = 'Drag inside the selected box to move it. Drag a corner to resize. Release to update the preview. Save Changes to keep your edits.';
  return () => { drag = null; };
}
