"""Role-bound original image files for Direct3D generation and retries."""
from direct3d_candidates import input_roles
from generation_profiles import COMFY_INPUT_FILES

EXTRA_FILES = {role: tuple('workflow-' + role + ext for ext in ('.png', '.jpg', '.webp'))
               for role in ('clay', 'left', 'back', 'right')}
REFERENCE_FILES = tuple(name for group in EXTRA_FILES.values() for name in group)


def original_files(profile_id, saved):
    roles = input_roles(profile_id)
    if not isinstance(saved, dict) or set(saved) != set(roles):
        raise ValueError('The required Direct3D reference images are missing.')
    for role, name in saved.items():
        if name not in (COMFY_INPUT_FILES if role == 'front' else EXTRA_FILES[role]):
            raise ValueError('Invalid original image for Direct3D ' + role + '.')
    return {role: saved[role] for role in roles}
