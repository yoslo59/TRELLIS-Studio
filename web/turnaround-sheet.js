// PixelArtistry's four-view sheet is a single horizontal row. The original
// crops follow one example; expose the actual bounds before replacing inputs.
const roles = ['Front', 'Left', 'Back', 'Right'];
const sourceBounds = [[0, 1024], [1179, 1925], [1973, 3122], [3225, 3977]];
export function sheetCrops(width, height, layout = 'equal') {
  if (!Number.isInteger(width) || !Number.isInteger(height) || width < 4 || !height ||
      width < height * 2 || width > 16384 || width * height > 32_000_000) {
    throw Error('Choose a horizontal sheet with four views in a single row (up to 32 megapixels).');
  }
  return roles.map((role, i) => {
    const [left, right] = layout === 'pixelartistry' ? sourceBounds[i].map(x => x / 4096) : [i / 4, (i + 1) / 4];
    return {role, left: Math.round(left * width), right: Math.round(right * width)};
  });
}

export function editSheet(file) {
  return new Promise((resolve, reject) => {
    const dialog = document.createElement('dialog');
    dialog.className = 'turnaround-dialog';
    dialog.setAttribute('aria-label', 'Crop four reference views');
    dialog.innerHTML = '<h2>Crop four reference views</h2><p>Keep one subject in each crop. Side views must show the subject at 90°.</p>' +
      '<label>Starting crops <select><option value="equal">Equal quarters</option><option value="pixelartistry">PixelArtistry example</option></select></label>' +
      '<div class="turnaround-crops"></div><p role="alert"></p><footer><button type="button" class="secondary">Cancel</button>' +
      '<button type="button" class="primary">Use four views</button></footer>';
    const source = new Image();
    const url = URL.createObjectURL(file);
    const picker = dialog.querySelector('select');
    const grid = dialog.querySelector('.turnaround-crops');
    const error = dialog.querySelector('[role=alert]');
    const [cancel, apply] = dialog.querySelectorAll('button');
    const finish = (result, problem) => {
      URL.revokeObjectURL(url);
      if (dialog.open) dialog.close();
      dialog.remove();
      if (problem) reject(problem);
      else resolve(result);
    };
    function render() {
      const crops = sheetCrops(source.naturalWidth, source.naturalHeight, picker.value);
      grid.replaceChildren();
      const rows = crops.map(({role, left, right}) => {
        const row = document.createElement('fieldset');
        row.innerHTML = '<legend></legend><canvas width="160" height="160"></canvas>' +
          '<label>Left (px)<input type="number" step="1"></label><label>Right (px)<input type="number" step="1"></label>';
        row.querySelector('legend').textContent = role;
        const [start, end] = row.querySelectorAll('input');
        for (const [field, value] of [[start,left], [end,right]]) {
          field.min = 0; field.max = source.naturalWidth; field.value = value;
        }
        grid.append(row);
        return {role, start, end, canvas: row.querySelector('canvas')};
      });
      function bounds({start, end}) {
        const x = start.valueAsNumber, stop = end.valueAsNumber;
        return Number.isInteger(x) && Number.isInteger(stop) && x >= 0 && stop <= source.naturalWidth && stop > x
          ? [x, stop - x] : null;
      }
      function draw() {
        apply.disabled = rows.some(row => !bounds(row));
        for (const row of rows) {
          const ctx = row.canvas.getContext('2d');
          ctx.clearRect(0, 0, 160, 160);
          const crop = bounds(row);
          if (!crop) continue;
          const [x, width] = crop, height = source.naturalHeight;
          const scale = 160 / Math.max(width, height);
          ctx.drawImage(source, x, 0, width, height, (160-width*scale)/2, (160-height*scale)/2, width*scale, height*scale);
        }
      }
      grid.oninput = draw;
      draw();
      apply.onclick = async () => {
        apply.disabled = picker.disabled = true;
        grid.inert = true;
        try {
          const files = [];
          for (const row of rows) {
            const [x, width] = bounds(row);
            const canvas = document.createElement('canvas');
            canvas.width = width; canvas.height = source.naturalHeight;
            canvas.getContext('2d').drawImage(source, -x, 0);
            const blob = await new Promise(done => canvas.toBlob(done, 'image/png'));
            if (!blob || blob.size > 25 * 1024 ** 2) throw Error('A cropped view exceeds 25 MB. Choose a smaller sheet.');
            const role = row.role.toLowerCase();
            files.push([role, new File([blob], file.name.replace(/\.[^.]+$/, '') + '-' + role + '.png', {type: 'image/png'})]);
          }
          if (dialog.open) finish(files);
        } catch (e) {
          error.textContent = e.message;
          apply.disabled = picker.disabled = grid.inert = false;
        }
      };
    }
    source.onload = () => {
      try {
        render();
        document.body.append(dialog);
        dialog.showModal();
      } catch (e) { finish(null, e); }
    };
    source.onerror = () => finish(null, Error('The sheet could not be decoded.'));
    picker.onchange = render;
    cancel.onclick = () => finish(null);
    dialog.oncancel = event => { event.preventDefault(); finish(null); };
    source.src = url;
  });
}
