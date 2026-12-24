"""Parent timings for a saved PT creation, relative to the start of its child."""
def parent_chain(child, pieces, start="rt0", end="rt1", end_for=None):
    if not child.get("stickTo"):
        return []
    by_id = {p["pieceId"]: p for p in pieces if p.get("pieceId")}
    seen = {id(child)}
    chain = []
    node = child
    while node.get("stickTo"):
        parent = by_id.get(node["stickTo"])
        if parent is None or id(parent) in seen:
            break
        # Keep each descriptor finite even if this is a previously resolved placement.
        pose = {k: v for k, v in parent.items() if k != "stickChain"}
        stop = end_for(parent) if end_for else parent[end]
        chain.append({"parent": pose, "offset": child[start] - parent[start],
                      "duration": max(0, stop - parent[start]), "bind": node.get("stickBind", [1, 0, 0, 1, 0, 0])})
        seen.add(id(parent))
        node = parent
    return chain
