"""The names of the feature types, for a process that has no geometry in it.

The MCP server shows them in the text of build. Taking them from
``core.features`` loaded OpenCASCADE and numpy into every server, 550 MB
and more for each open chat, also in one that never made a part. A test
holds this list against ``FEATURE_TYPES``
(tests/test_mcp_idle_memory.py), so it cannot fall behind.
"""

FEATURE_NAMES = ("sketch",) + tuple("""
    bed_split bend_part body_joint boss chamfer code coil combine
    contour_flange convert_mesh core_cavity corner_seam coupon decal
    delete_body derive direct dovetail emboss extrude face_draft
    face_pattern fillet finger_joint flange fold frame_ends frame_member
    grill hem hinge hole import knurl lightening lip loft mirror move
    pattern pipe_fitting pipe_run plain_threads primitive punch repair_body
    replace_face rest revolve rib shaft sheet_face shell sketch3d snap_fit
    split stored_body surface_extend surface_open surface_patch
    surface_ruled surface_sculpt surface_stitch surface_thicken surface_trim
    sweep tab_slot tbolt_pocket teardrop thread twist twist_lock ucs
    workaxis workplane workpoint
""".split())
