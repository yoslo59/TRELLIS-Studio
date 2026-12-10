// Named data transfers between the stages used by the native workers.
const game = {
  columns: [
    ['reference','193','368','55','15'], ['312','56','242','316','40','319','117','87'],
    ['199','125','108','3','119','279','126'], ['18','94','23','decode'],
    ['325','327','328'], ['335','337','338'], ['341','342','374'],
    ['375','354','355','356','387'], ['358','364','357','376'], ['377','384','export'],
  ],
  stages: {
    decode: {title: 'Decode surface', type: 'mesh'},
  },
  links: [
    ['reference','312','image'], ['193','312','image'], ['312','56','image'], ['55','56','model'],
    ['56','242','condition'], ['312','3','image'], ['15','3','model'], ['242','3','condition'],
    ['316','40','condition'], ['316','319','condition'], ['40','199','model'], ['319','199','model'],
    ['40','279','model'], ['319','279','model'], ['199','125','model'], ['125','108','model'],
    ['108','3','model'], ['87','3','latent'], ['3','119','latent'], ['117','119','model'],
    ['119','18','latent'], ['279','126','model'], ['126','18','model'], ['126','23','model'],
    ['18','94','latent'], ['117','94','model'], ['94','23','latent'], ['23','decode','latent'],
    ['117','decode','model'], ['decode','325','mesh'], ['325','327','mesh'], ['327','328','mesh'],
    ['328','335','mesh'], ['335','337','mesh'], ['337','338','mesh'], ['328','341','mesh'],
    ['338','341','mesh'], ['341','342','mesh'], ['342','374','mesh'], ['374','375','mesh'],
    ['reference','375','image'], ['368','375','image'], ['387','375','condition'],
    ['356','357','model'], ['356','376','model'], ['354','358','model'], ['354','364','model'],
    ['355','358','model'], ['355','364','model'], ['357','358','condition'], ['357','364','condition'],
    ['376','358','condition'], ['376','364','condition'], ['375','358','image'], ['375','364','image'],
    ['358','377','texture'], ['364','377','texture'], ['377','384','texture'], ['342','384','mesh'],
    ['384','export','mesh'],
  ],
};

const detail = {
  columns: [
    ['reference','12','44'], ['17','pixal','41'], ['11','14','20'], ['42','22','23'],
    ['25','hd-ultratex','export'],
  ],
  stages: {
    pixal: {title: 'PiXal3D shape', type: 'geometry', geometry_backend: 'pixal3d'},
    'hd-ultratex': {title: 'UltraTex multiview', type: 'texture', texture_method: 'ultratex'},
  },
  links: [
    ['reference','12','image'], ['reference','pixal','image'], ['44','pixal','condition'],
    ['12','17','image'], ['44','17','model'], ['17','41','mesh'], ['pixal','41','mesh'],
    ['41','11','mesh'], ['11','14','mesh'], ['14','20','mesh'], ['12','20','image'],
    ['44','20','model'], ['20','42','mesh'], ['42','22','mesh'], ['22','23','mesh'],
    ['23','25','mesh'], ['12','25','image'], ['44','25','model'],
    ['25','export','mesh','trellis'], ['25','hd-ultratex','mesh'],
    ['reference','hd-ultratex','image'], ['hd-ultratex','export','mesh'],
  ],
};

const gameMultiColumns = [['reference','316','pixal'], ['325','327','328'], ['335','337','338'], ['341','342','374'],
  ['368','375','354','355','356','387'], ['358','364','357','376'], ['377','384','export']];
const gameMultiNodes = new Set(gameMultiColumns.flat());
const gameMulti = {
  columns: gameMultiColumns,
  stages: {pixal: {title: 'Pixal3D multi-view shape · 1024', type: 'geometry', geometry_backend: 'pixal3d'}},
  links: [['reference','pixal','image'], ['316','pixal','condition'], ['pixal','325','mesh'],
    ...game.links.filter(([from,to]) => from !== 'reference' && gameMultiNodes.has(from) && gameMultiNodes.has(to)),
    ['reference','375','image']],
};

const turnaround = {
  columns: [
    ['reference','12','44'], ['turn-cameras','turn-checkpoint','turn-structure'],
    ['turn-low','turn-upsample','turn-high','pixal'], ['41','11','14'], ['20','42','22','23'],
    ['25','hd-ultratex','export'],
  ],
  stages: {
    'turn-cameras': {title: '4 views · 90° orbit · 20° FOV', type: 'reference'},
    'turn-checkpoint': {title: 'Pixal3D multiview · INT8', type: 'geometry'},
    'turn-structure': {title: 'Sparse structure · 12 Euler steps', type: 'geometry'},
    'turn-low': {title: 'Shape at 512 · 20 Euler steps', type: 'geometry'},
    'turn-upsample': {title: 'Upsample shape · 512 → 1536', type: 'geometry'},
    'turn-high': {title: 'Shape at 1536 · 12 Euler steps', type: 'geometry'},
    pixal: {title: 'Decode 1536 surface', type: 'mesh'},
    'hd-ultratex': detail.stages['hd-ultratex'],
  },
  links: [
    ['reference','12','image'], ['reference','turn-cameras','image'], ['turn-cameras','turn-structure','condition'],
    ['turn-checkpoint','turn-structure','model'], ['turn-checkpoint','turn-low','model'], ['turn-checkpoint','turn-high','model'],
    ['turn-structure','turn-low','latent'], ['turn-low','turn-upsample','latent'],
    ['turn-upsample','turn-high','latent'], ['turn-high','pixal','latent'], ['pixal','41','mesh'],
    ...detail.links.filter(([from,to]) => !['reference','pixal','17'].includes(from) && !['pixal','17'].includes(to)
      && !(from === '25' && to === 'export')),
    ['reference','hd-ultratex','image'],
  ],
};

const endpoints = {
  reference: {title: 'Reference image', type: 'reference'},
  export: {title: 'Model GLB', type: 'output'},
};

// The retired native recipe is still readable on its saved jobs. Values come from the job.
const archivedGameStages = {
  "316": "Geometry engine",
  "312": "Reference crop",
  "193": "Background model (geometry)",
  "15": "Image encoder",
  "55": "Camera model",
  "56": "Camera estimation",
  "242": "Field of view",
  "3": "Sparse structure sampling",
  "108": "Structure timestep shift",
  "125": "Structure guidance rescale",
  "87": "Initial structure",
  "119": "Structure decoding",
  "18": "Shape sampling · first pass",
  "126": "Shape guidance rescale",
  "199": "Guidance override · first pass",
  "23": "Shape sampling · second pass",
  "94": "Shape upsampling",
  "279": "Guidance override · second pass",
  "40": "TRELLIS.2 checkpoint",
  "319": "Pixal3D checkpoint",
  "117": "Geometry decoder",
  "325": "QuadDC reconstruction",
  "327": "WTiVo surface closure",
  "328": "Dense donor reduction",
  "335": "Game mesh reduction",
  "337": "UV unwrapping",
  "338": "Smooth normals",
  "341": "Normal and material bake",
  "342": "Texture-safe weld",
  "368": "Background model (texture)",
  "354": "UltraTex diffusion model",
  "355": "UltraTex VAE",
  "356": "UltraTex text encoder",
  "357": "UltraTex positive prompt",
  "376": "UltraTex negative prompt",
  "374": "Texture UVs",
  "375": "Texture reference alignment",
  "358": "UltraTex albedo views",
  "364": "UltraTex metallic and roughness views",
  "377": "Texture atlas bake",
  "384": "Material assembly",
  "387": "Texture memory and tiling",
};
function archivedGameWorkflow(settings) {
  const values = settings.workflow_options || {};
  const advanced = Object.entries(archivedGameStages).map(([id,title]) => ({
    id,title,fields:Object.keys(values[id] || {}).map(name=>({name,label:name.replaceAll('_',' ')})),
  }));
  return {advanced,topology:game,available:false};
}

// Saved native jobs predate the separate ComfyUI profile IDs. Their settings
// and previews still refer to the topology shipped with the native worker.
export function recordedWorkflow(workflow, settings) {
  if (!workflow && settings?.workflow_id === 'game_asset_native') workflow = archivedGameWorkflow(settings);
  if (!workflow || settings?.view_mode !== 'multi') return workflow;
  if (settings.workflow_id === 'game_asset_native') {
    const advanced = workflow.advanced.filter(stage => gameMultiNodes.has(stage.id))
      .map(stage => stage.id === '316' ? {...stage, multiview_only:true} : stage);
    return {...workflow, advanced, topology:gameMulti};
  }
  if (settings.workflow_id === 'high_detail_native' && settings.pixal3d_recipe === 'turnaround_1536_v1') {
    return {...workflow, topology:turnaround, advanced:workflow.advanced.filter(stage=>stage.id!=='17').map(stage =>
      stage.id === '44' ? {...stage, pixal3d_recipe:settings.pixal3d_recipe} : stage)};
  }
  return workflow;
}

export function workflowTopology(stages, recipe) {
  if (!recipe) {
    const gameSwitch = stages.find(stage => stage.id === '316');
    const pixalRecipe = stages.find(stage => stage.id === '44')?.pixal3d_recipe;
    recipe = pixalRecipe === 'turnaround_1536_v1' ? turnaround : gameSwitch?.multiview_only ? gameMulti : gameSwitch ? game : detail;
  }
  const placed = new Set(recipe.columns.flat());
  const nodes = new Map(Object.entries({...Object.fromEntries(Object.entries(endpoints).filter(([id]) => placed.has(id))),
    ...recipe.stages}).map(([id, node]) => [id, {id, ...node}]));
  for (const stage of stages) {
    if (recipe === turnaround && stage.id === '17') continue;
    nodes.set(stage.id, stage);
  }
  const columns = recipe.columns.map(column => column.filter(id => nodes.has(id)));
  const remainder = [...nodes.keys()].filter(id => !placed.has(id));
  if (remainder.length) columns.push(remainder);
  return {nodes, columns, links: recipe.links.filter(([from, to]) => nodes.has(from) && nodes.has(to))};
}
