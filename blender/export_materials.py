import bpy
import os
import json
import array
import time

# export_materials.py v0.1 
# Blender version >=5.1.2
#
# The python script for baking and export PBR-Materials (Albedo, Normal, ORM maps)
#
# Shading Example:
#
# [Base Color] (Color)  -------------.
#                                     \
#                                      `-----------> [Multiply] (A)
#                                                    [Multiply] (Result) --> [Principled BSDF] (Base Color)
# 
# [ORM] (Color) ----> [Separate Color] 
#                     [Separate Color] (Red)   ----> [Multiply] (B)
#                     [Separate Color] (Green) ----------------------------> [Principled BSDF] (Roughness)
#                     [Separate Color] (Blue)  ----------------------------> [Principled BSDF] (Metallic)
# 
#                                         [Bump] (Normal)------------------> [Principled BSDF] (Normal)
# [Normal] (Color) ---------------------  [Bump] (Height)
#                                                                            [Principled BSDF] (BSDF) ----> [Material Output] (Surface)



# === SETTINGS ===
RESOLUTION = 1024                    # Texture resolution (512, 1024, 2048, etc.)
OUTPUT_DIR = bpy.path.abspath("//mats/")  # Save folder (located next to the .blend file)
# =================

def update_blender_ui():
    try:
        bpy.ops.wm.redraw_timer(type='DRAW_WIN_SWAP', iterations=1)
    except:
        pass
    
def create_plane():
    bpy.ops.mesh.primitive_plane_add(size=2.0, enter_editmode=False, align='WORLD', location=(0, 0, 0), scale=(1, 1, 1))
    obj = bpy.context.active_object
    obj.select_set(True)

    obj.name = "__temp_bake_plane__"
    
    if hasattr(obj.data, "polygons"):
        for polygon in obj.data.polygons:
            polygon.use_smooth = True
    
    return obj

def delete_object(obj):
    if not obj:
        return;
    
    # Безопасно сохраняем ссылку на меш перед удалением объекта
    mesh_to_remove = obj.data if hasattr(obj, "data") else None
    mesh_name = mesh_to_remove.name if mesh_to_remove else None
    
    if obj != bpy.context.active_object:
        bpy.context.view_layer.objects.active = obj
        # (Необязательно) Дополнительно выделяем его во вьюпорте
        obj.select_set(True)
    
    bpy.ops.object.delete(use_global=False)
    
    # Полностью вычищаем данные геометрии (меша) из памяти Blender
    if mesh_name and mesh_name in bpy.data.meshes:
        try:
            bpy.data.meshes.remove(bpy.data.meshes[mesh_name], do_unlink=True)
        except Exception as e:
            print(f"Warning clearing temporary mesh: {e}")
    

def bind_material(obj, mat):
    if len(obj.data.materials) == 0:
        obj.data.materials.append(mat)
    else:
        obj.data.materials[0] = mat

def create_bake_image(name, width, height, is_color=True):
    """Creates an empty texture for baking"""
    if name in bpy.data.images:
        bpy.data.images.remove(bpy.data.images[name])
    img = bpy.data.images.new(name, width=width, height=height, alpha=True)
    if not is_color:
        img.colorspace_settings.name = 'Non-Color'
    return img

def setup_baking_environment():
    """Configures Cycles for baking"""
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    # Use GPU if available to speed up the process
    if bpy.context.preferences.addons.get('cycles'):
        scene.cycles.device = 'GPU'
        
    scene.render.bake.target = 'IMAGE_TEXTURES' # Explicitly set the target just in case
    scene.cycles.samples = 16 # For older versions (or global samples)
    # For modern Blender versions, this is used:
    scene.render.bake.use_automatic_name = False
    
    # Do not hold old meshes in Cycles
    scene.render.use_persistent_data = False

def bake_map(mat, node_tree, target_img, bake_type, pass_filter=None):
    """Creates a temporary texture node, selects it, and starts the Bake process"""
    # Create the texture node where the render will go
    bake_node = node_tree.nodes.new('ShaderNodeTexImage')
    bake_node.image = target_img
    node_tree.nodes.active = bake_node
    bake_node.select = True
    
    # Unselect other nodes
    for n in node_tree.nodes:
        if n != bake_node:
            n.select = False
            
    # Configure bake parameters
    # Create a temporary plane (it has a perfect flat UV layout)
    temp_obj = create_plane()
    bind_material(temp_obj, mat)
    
    if pass_filter:
        bpy.ops.object.bake(type=bake_type, pass_filter=pass_filter, margin=2)
    else:
        bpy.ops.object.bake(type=bake_type, margin=2)
        
    temp_obj.hide_viewport = False

    while temp_obj.data.materials:
        temp_obj.data.materials.pop(index=0)

    delete_object(temp_obj)
    # Remove the temporary node
    node_tree.nodes.remove(bake_node)
                    
    bpy.context.view_layer.update()
    # update_blender_ui()
    time.sleep(0.05) 

def process_single_mat(mat):
    MATERIAL_NAME = mat.name
    if not mat or not mat.use_nodes:
        print(f"Skip: Material '{MATERIAL_NAME}' not found or does not use nodes.")
        return
        
    node_tree = mat.node_tree
    setup_baking_environment()
    
    print("--- Starting PBR Maps Baking ---")
    
    # 1. Base Color (Albedo) Baking
    print("Baking Base Color...")
    albedo_img = create_bake_image(f"{MATERIAL_NAME}_albedo", RESOLUTION, RESOLUTION, is_color=True)
    bake_map(mat, node_tree, albedo_img, 'DIFFUSE', pass_filter={'COLOR'})
    albedo_img.filepath_raw = os.path.join(OUTPUT_DIR, f"{MATERIAL_NAME}_albedo.png")
    albedo_img.save()
    bpy.data.images.remove(albedo_img)
    
    # 2. Normal Map Baking
    print("Baking Normal...")
    normal_img = create_bake_image(f"{MATERIAL_NAME}_normal", RESOLUTION, RESOLUTION, is_color=False)
    
    bake_map(mat, node_tree, normal_img, 'NORMAL')

    normal_img.filepath_raw = os.path.join(OUTPUT_DIR, f"{MATERIAL_NAME}_normal.png")
    normal_img.save()
    bpy.data.images.remove(normal_img)

    # 3. Baking ORM components (AO, Roughness, Metallic) individually
    print("Baking ORM components (AO)...")
    ao_img = create_bake_image("temp_ao", RESOLUTION, RESOLUTION, is_color=False)
    bake_map(mat, node_tree, ao_img, 'AO')  
    
    print("Baking ORM components (Roughness)...")
    rough_img = create_bake_image("temp_rough", RESOLUTION, RESOLUTION, is_color=False)
    bake_map(mat, node_tree, rough_img, 'ROUGHNESS')
    
    print("Baking ORM components (Metallic)...")
    metal_img = create_bake_image("temp_metal", RESOLUTION, RESOLUTION, is_color=False)
    # Cycles doesn't have a direct Metallic bake type, so we use GLOSSY COLOR as an approximation
    # Alternatively, if you have a node material, the script reads the slider. But for baking procedural maps:
    bake_map(mat, node_tree, metal_img, 'GLOSSY', pass_filter={'COLOR'})

    # Channel packing the ORM texture (R=AO, G=Roughness, B=Metallic)
    print("Packing ORM map...")
    orm_img = create_bake_image(f"{MATERIAL_NAME}_orm", RESOLUTION, RESOLUTION, is_color=False)

    # Этот синтаксис[:] выгружает пиксели мгновенно на уровне C без вылетов
    pixels_ao = ao_img.pixels[:]
    pixels_rough = rough_img.pixels[:]
    pixels_metal = metal_img.pixels[:]
    
    # Создаем базовый список
    orm_pixels = [1.0] * (RESOLUTION * RESOLUTION * 4)
    
    # Упаковываем каналы срезами шаг 4
    orm_pixels[0::4] = pixels_ao[0::4]
    orm_pixels[1::4] = pixels_rough[0::4]
    orm_pixels[2::4] = pixels_metal[0::4]
    
    orm_img.pixels[:] = orm_pixels
    orm_img.update()
    
    orm_img.filepath_raw = os.path.join(OUTPUT_DIR, f"{MATERIAL_NAME}_orm.png")
    orm_img.save()
    bpy.data.images.remove(orm_img)
    update_blender_ui()

    # Remove temporary images used for ORM assembly
    bpy.data.images.remove(ao_img)
    bpy.data.images.remove(rough_img)
    bpy.data.images.remove(metal_img)

    # 4. Displacement (Height Map) Baking
    # TODO
   
    # Clear memory
    bpy.ops.outliner.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)  

    print(f"--- Baking completed! Files saved to: {OUTPUT_DIR} ---")
    
    print(f"--- Exporting json config ---")
    
    # Default configuration structure
    config = {
        "material_name": MATERIAL_NAME,
        "textures": {
            "albedo": f"{MATERIAL_NAME}_albedo.png",
            "normal": f"{MATERIAL_NAME}_normal.png",
            "orm": f"{MATERIAL_NAME}_orm.png"
        },
        "intensities": {
            "albedo": [1.0, 1.0, 1.0, 1.0],
            "metallic": 1.0,
            "roughness": 1.0,
            "ao": 1.0,                # AO intensity coefficient
            "normal": 1.0
        }
    }
    
    nodes = node_tree.nodes
    bsdf = next((n for n in nodes if n.type == 'BSDF_PRINCIPLED'), None)
    
    if bsdf:
        # 1. Extract base color and default parameters
        config["intensities"]["albedo"] = list(bsdf.inputs['Base Color'].default_value)
        config["intensities"]["roughness"] = bsdf.inputs['Roughness'].default_value
        config["intensities"]["metallic"] = bsdf.inputs['Metallic'].default_value

    # 2. Look for normal strength (Normal Map Node)
    normal_map_node = next((n for n in nodes if n.type == 'NORMAL_MAP'), None)
    if normal_map_node:
        config["intensities"]["normal"] = normal_map_node.inputs['Strength'].default_value
        
    # Save the final JSON configuration
    json_path = os.path.join(OUTPUT_DIR, f"{MATERIAL_NAME}_config.json")
    with open(json_path, 'w') as f:
        json.dump(config, f, indent=4)
    
    print(f"Successfully exported to: {json_path}")
        
def main():
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)
        
    # Retrieve ALL materials registered in the current blend-file
    all_materials = [m for m in bpy.data.materials if not m.is_grease_pencil]
    
    if not all_materials:
        print("No materials found in the project for export!")
        return

    print(f"Found materials for baking: {len(all_materials)}")

    for mat in all_materials:
        # Ignore the temporary material itself if it was created, and system placeholders
        if mat.name.startswith("_temp"):
            continue
        try:
            bpy.context.preferences.edit.use_global_undo = False
            process_single_mat(mat)
        except Exception as e:
            print(f"!!! Failed to bake material {mat.name}. Error: {e}")
        finally:
            bpy.context.preferences.edit.use_global_undo = True

if __name__ == "__main__":
    main()
