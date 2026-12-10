const pair = ['front', 'clay'];
const four = ['front', 'left', 'back', 'right'];

export function direct3dRoles(workflow) {
  const inputs = workflow?.direct3d_inputs;
  if (!Array.isArray(inputs)) return null;
  for (const roles of [pair, four]) {
    if (roles.length === inputs.length && roles.every(role => inputs.includes(role))) return roles;
  }
  throw Error('Unsupported Direct3D reference configuration.');
}

export function savedDirect3dReferences(settings) {
  if (!['direct3d_max_detail', 'direct3d_low_poly', 'direct3d_low_vram', 'direct3d_multiview'].includes(settings.workflow_id)) return null;
  const roles = settings.workflow_id === 'direct3d_multiview' ? four : pair;
  const saved = settings.direct3d_inputs;
  if (!saved || typeof saved !== 'object' || Object.keys(saved).length !== roles.length
      || roles.some(role => !['.png', '.jpg', '.webp'].some(ext =>
        saved[role] === (role === 'front' ? 'workflow-input' : 'workflow-' + role) + ext))) {
    throw Error('The saved Direct3D references are incomplete.');
  }
  return roles.map(role => ({role, file: saved[role]}));
}

export function writeDirect3dReferences(form, roles, getFile) {
  if (roles.some(role => !getFile(role))) throw Error('Add every required Direct3D reference.');
  for (const role of roles) form.set(role === 'front' ? 'image' : role + '_image', getFile(role));
}
