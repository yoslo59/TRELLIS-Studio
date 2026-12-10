import {textureMethodChoices} from './texture-methods.js?v=figure-master-ultratex';
import {icon} from './card-menu.js?v=3.4.0';
import {requiresMultiview, highDetailMultiviewProfile, gameAssetMultiviewProfile, turnaroundProfile} from './multiview-inputs.js?v=native-pixal-multiview';

export const createGoals = Object.freeze([
  {id: 'game', label: 'Game asset', icon: 'gamepad', caption: 'Real-time and low-poly models',
    profiles: ['game_asset_native', 'hi3d_comfy_lowpoly_1024', 'direct3d_low_poly', gameAssetMultiviewProfile, 'game_asset_character_part'],
    help: 'Create a lightweight model for a real-time scene. Review its mesh and materials before export.'},
  {id: 'detail', label: 'Detailed model', icon: 'wire', caption: 'High-detail geometry and textures',
    profiles: ['high_detail_native', 'hi3d_comfy_1024', 'hi3d_comfy_1536', 'direct3d_max_detail', 'direct3d_low_vram', 'high_detail'],
    help: 'Create a dense master for close-up inspection. Prepare a lighter game copy later if needed.'},
  {id: 'multiview', label: 'Model from multiple views', icon: 'camera', caption: 'Side views or a turnaround sheet',
    help: 'Use matching views of the same subject.'},
  {id: 'character', label: 'Character to animate', icon: 'skeleton', caption: 'Whole characters or separate parts',
    profiles: ['game_asset_native', gameAssetMultiviewProfile, 'hi3d_comfy_lowpoly_1024', 'game_asset_character_part'],
    help: 'For humanoids, use a front T-pose or A-pose with separated limbs. Review the mesh, then rig it in Animate. Rigging and animation are separate steps.'},
  {id: 'improve', label: 'Improve an existing model', icon: 'model-edit', caption: 'Start from a 3D file',
    help: 'Import a 3D file, then use Prepare or Texture Projection on the completed model. You can also open a model already in your collection.'},
]);

// Suggestions use the same built-in catalogue as the profile selector. Never
// substitute a retired recipe, a user's copy, or an assumed hardware profile.
export function recommendCreateGoal(id, profiles = [], preferred = '') {
  const goal = createGoals.find(item => item.id === id);
  if (!goal) return null;
  if (id === 'improve') return {goal, action: 'import'};
  const builtins = profiles.filter(item => item.builtin && !item.retired);
  const matching = id === 'multiview' ? builtins.filter(requiresMultiview)
    : goal.profiles.map(key => builtins.find(item => item.id === key)).filter(Boolean);
  const ready = matching.filter(item => item.workflow?.available !== false);
  const choices = ready.length ? ready : matching;
  const profile = choices.find(item => item.id === preferred) || choices[0];
  if (!profile) return {goal, action: 'profile', choices, profile: null,
    reason: 'No matching built-in profile is in your catalogue.'};
  const method = profile.settings?.workflow_options?.['25']?.texture_method ??
    profile.workflow?.advanced?.find(stage => stage.id === '25')?.fields
      ?.find(field => field.name === 'texture_method')?.default ?? profile.settings?.texture_method;
  return {goal, action: 'profile', choices, profile, ultratex: method === 'ultratex',
    available: profile.workflow?.available,
    reason: profile.workflow?.available === false
      ? profile.workflow.reason || 'Optional generation components are not ready on this installation.' : ''};
}

const el = (tag, className, text) => {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
};

function referenceHint(profile) {
  if (profile?.id === 'game_asset_character_part') return 'Use one image of an isolated character part. Assemble the exported parts before rigging.';
  if (profile?.id === turnaroundProfile) return 'Supply four views at 90° intervals or crop a four-panel horizontal sheet.';
  if (profile?.workflow?.direct3d_inputs?.includes('clay')) return 'Supply a front color image and an aligned clay render of the same subject.';
  if (profile?.id === 'direct3d_multiview') return 'Supply front, left, back and right views of the same subject.';
  if ([highDetailMultiviewProfile, gameAssetMultiviewProfile].includes(profile?.id)) return 'Supply a front view and at least one side or back view, up to four images.';
  return '';
}

export function createCreateGuide({host, getProfiles, selectProfile, openImport, openCollection, openAdvanced}) {
  const choices = el('div', 'create-goal-choices');
  choices.setAttribute('role', 'group');
  choices.setAttribute('aria-label', 'What would you like to make?');
  const detail = el('div', 'create-goal-detail');
  detail.hidden = true;
  const heading = el('strong');
  const profileField = el('label', 'create-goal-profile', 'Profile for this goal');
  const picker = el('select');
  picker.id = 'createGoalProfile';
  profileField.htmlFor = picker.id;
  profileField.append(picker);
  const help = el('p');
  const readiness = el('p', 'create-goal-readiness');
  readiness.setAttribute('role', 'status');
  const rig = el('p', 'create-goal-readiness');
  const install = el('a', 'create-goal-link', 'Component installation guide');
  install.href = 'https://github.com/yoslo59/TRELLIS-Studio/blob/main/docs/NATIVE_PROFILES.md#windows-setup';
  install.target = '_blank';
  install.rel = 'noopener noreferrer';
  const terms = el('details', 'create-goal-terms');
  terms.append(el('summary', '', 'UltraTex component information'));
  const previewName = textureMethodChoices.find(([id]) => id === 'ultratex')[1];
  terms.append(el('p', '', `This recipe uses UltraTex for its textures. The “${previewName}” texture option is a separate compatibility component. Review the third-party notices when choosing components.`));
  const notices = el('a', 'create-goal-link', 'Third-party notices');
  notices.href = 'https://github.com/yoslo59/TRELLIS-Studio/blob/main/THIRD_PARTY_NOTICES.md';
  notices.target = '_blank';
  notices.rel = 'noopener noreferrer';
  terms.append(notices);
  const apply = el('button', 'secondary');
  apply.type = 'button';
  const collection = el('button', 'quiet', 'Open collection');
  collection.type = 'button';
  collection.onclick = openCollection;
  const caution = el('p', 'create-goal-caution', 'Use profile replaces current profile settings. Matching-run times appear in Generation Settings.');
  const feedback = el('p', 'create-goal-feedback');
  feedback.setAttribute('role', 'status');
  const advanced = el('button', 'quiet create-goal-advanced', 'Advanced settings & current graph');
  advanced.type = 'button';
  advanced.onclick = openAdvanced;
  detail.append(heading, profileField, help, readiness, rig, install, terms, apply, collection, caution, feedback, advanced);
  host.append(choices, detail);
  let selected = '', preferred = '', status = {};
  picker.oninput = picker.onchange = event => {
    // This picker only previews a recipe. Form-wide input handlers apply to generation settings.
    event.stopPropagation();
    preferred = picker.value;
    update();
  };

  function update() {
    const suggestion = recommendCreateGoal(selected, getProfiles(), preferred);
    detail.hidden = !suggestion;
    if (!suggestion) return;
    const imported = suggestion.action === 'import';
    const options = suggestion.choices || [];
    profileField.hidden = options.length < 2;
    heading.hidden = !profileField.hidden;
    heading.textContent = imported ? 'Start from a 3D model' : suggestion.profile?.name || 'Profile unavailable';
    if (picker.options.length !== options.length || options.some((p, i) => picker.options[i].value !== p.id || picker.options[i].text !== p.name)) {
      picker.replaceChildren(...options.map(p => new Option(p.name, p.id)));
    }
    preferred = suggestion.profile?.id || '';
    picker.value = preferred;
    help.textContent = referenceHint(suggestion.profile) || suggestion.goal.help;
    apply.textContent = imported ? 'Import model' : 'Use profile';
    apply.disabled = !imported && !suggestion.profile;
    collection.hidden = !imported;
    caution.hidden = imported;
    advanced.hidden = imported;
    terms.hidden = !suggestion.ultratex;
    install.hidden = imported || !suggestion.reason;
    readiness.textContent = imported ? '' : suggestion.reason ? `Needs attention · ${suggestion.reason}`
      : suggestion.available === true ? 'Generation components available on this installation.'
      : 'Studio checks component availability before generation.';
    readiness.hidden = !readiness.textContent;
    rig.textContent = selected === 'character' && status.unirig?.ready === false
      ? `Rigging needs attention · ${status.unirig.message || 'UniRig is not ready. Check the Animate workspace.'}` : '';
    rig.hidden = !rig.textContent;
  }
  for (const goal of createGoals) {
    const button = el('button', 'create-goal-choice');
    const mark = el('span', 'create-goal-mark');
    mark.append(icon(goal.icon));
    const label = el('span', 'create-goal-label');
    label.append(el('strong', 'create-goal-title', goal.label), el('small', 'create-goal-caption', goal.caption));
    const selectedMark = el('span', 'create-goal-selected');
    selectedMark.append(icon('check'));
    button.append(mark, label, selectedMark);
    button.type = 'button';
    button.setAttribute('aria-label', goal.label);
    button.dataset.createGoal = goal.id;
    button.setAttribute('aria-pressed', 'false');
    button.onclick = () => {
      selected = goal.id;
      preferred = '';
      for (const peer of choices.children) peer.setAttribute('aria-pressed', String(peer === button));
      feedback.textContent = '';
      update();
    };
    choices.append(button);
  }
  apply.onclick = () => {
    const suggestion = recommendCreateGoal(selected, getProfiles(), preferred);
    if (suggestion?.action === 'import') return openImport();
    if (!suggestion?.profile) return;
    if (suggestion.profile.id !== preferred) { update(); return; }
    selectProfile(suggestion.profile.id);
    feedback.textContent = `${suggestion.profile.name} selected. Add a reference image and review Generation Settings.`;
    // Keep the source picker within reach after the explicit choice. The guide
    // can be reopened without affecting the applied settings.
    const panel = host.closest('.create-goal-guide');
    if (panel) {
      panel.open = false;
      panel.querySelector('summary')?.focus({preventScroll: true});
    }
  };
  return {update, setCapabilities(value) { status = value || {}; update(); }};
}
