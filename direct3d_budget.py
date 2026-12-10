"""Honor the final Direct3D Low Poly triangle budget before generating UVs."""


def _best_reduction(count, target, reduce):
    # The simplifier can discard duplicate faces as it collapses edges. Calibrate
    # once from the same donor and keep the closest usable mesh under the budget.
    requested = target
    best = None
    for _ in range(2):
        candidate = reduce(requested)
        actual = len(candidate[1])
        if 0 < actual <= target and (best is None or actual > len(best[1])):
            best = candidate
        if actual == 0 or target * .98 <= actual <= target:
            break
        gap = target - actual
        requested = min(count - 1, max(4, target + (gap // 2 if gap > 0 else gap)))
        if requested == target:
            break
    if best is None:
        raise ValueError(f"Direct3D could not reduce {count:,} triangles to the {target:,}-triangle budget.")
    return best


def fit_mesh_budget(mesh, target):
    """Keep an in-budget mesh intact, or complete its surface reduction on the CPU."""
    counts = mesh.face_counts
    if counts is None:
        counts = [len(item) for item in mesh.faces] if isinstance(mesh.faces, list) else [mesh.faces.shape[-2]]
    if max(map(int, counts), default=0) <= target:
        return mesh

    import torch
    from comfy_extras.mesh3d.postprocess.qem_decimate import QEMConfig, clean_mesh, qem_simplify
    from comfy_extras.nodes_mesh_postprocess import _process_mesh_batch

    # Preserve small disconnected features. The pinned QEM's default post-cleaner
    # prunes small components and slivers. The final clean here only removes
    # duplicates, zero-area faces and unused vertices.
    config = QEMConfig(placement_mode="midpoint", enforce_link_condition=False, postclean=False,
                       max_iterations=96)

    def finish_item(vertices, faces, colors):
        count = len(faces)
        if count <= target:
            return vertices, faces, colors
        xyz, indices = vertices.detach().cpu(), faces.detach().cpu()
        rgb = colors.detach().cpu() if colors is not None else None
        if not torch.isfinite(xyz).all() or int(indices.min()) < 0 or int(indices.max()) >= len(xyz):
            raise ValueError("Invalid Direct3D surface before budget reduction.")

        def reduce(requested):
            v, f, c = qem_simplify(xyz, indices, requested, colors=rgb, config=config)
            if not len(f):
                return v, f, c
            if not torch.isfinite(v).all() or int(f.min()) < 0 or int(f.max()) >= len(v):
                raise ValueError("Invalid Direct3D surface after budget reduction.")
            return clean_mesh(v, f, c)

        v, f, c = _best_reduction(count, target, reduce)
        print(f"Direct3D Low Poly budget: {count:,} -> {len(f):,} triangles (target {target:,})", flush=True)
        return v.to(vertices), f.to(faces), c.to(colors) if c is not None else None

    result = _process_mesh_batch(mesh, finish_item)[0]
    result.uvs = result.normals = result.tangents = None
    return result
