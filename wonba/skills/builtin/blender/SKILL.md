# Blender automation

Generate 3D scenes/renders by running Blender Python scripts in the background.

- Write a bpy script; run it with blender_run_script(script, output?). It runs `blender --background --python`.
- Save renders inside the workspace (bpy.context.scene.render.filepath) and verify the output file exists (fs_info).
