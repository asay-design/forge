import bpy


def build():
    """Clear the scene and add a 2 m cube named Crate at the origin."""
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    bpy.ops.mesh.primitive_cube_add(size=2.0, location=(0, 0, 1))
    bpy.context.active_object.name = "Crate"
