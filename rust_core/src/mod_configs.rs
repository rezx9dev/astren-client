//! Native 20-Mod High-FPS Config Generator with Atomic Writes & .orig.bak Backups.

use serde_json::json;
use std::fs::{self, File};
use std::io::Write;
use std::path::Path;

fn compute_chunk_threads(cores: usize) -> usize {
    if cores <= 2 {
        1
    } else if cores <= 4 {
        2
    } else if cores <= 8 {
        (cores / 2).max(3)
    } else if cores <= 16 {
        (cores.saturating_sub(4)).min(8)
    } else {
        (cores / 2).min(12)
    }
}

fn write_atomic(target: &Path, content: &str) -> bool {
    if let Some(parent) = target.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let tmp = target.with_extension("astren.tmp");
    if let Ok(mut f) = File::create(&tmp) {
        if f.write_all(content.as_bytes()).is_ok() {
            let _ = f.flush();
            if fs::rename(&tmp, target).is_ok() {
                return true;
            }
        }
    }
    let _ = fs::remove_file(&tmp);
    false
}

pub fn cmd_tune_mod_configs(args: &[String]) {
    let game_arg = match args.first() {
        Some(s) => s,
        None => {
            eprintln!("Usage: tune-mod-configs <game_dir> [overwrite] [gpu_vendor] [gpu_class]");
            std::process::exit(1);
        }
    };
    let overwrite = args.get(1).map(|s| s == "1" || s == "true").unwrap_or(false);
    let gpu_vendor = args.get(2).map(|s| s.to_lowercase()).unwrap_or_default();
    let gpu_class = args.get(3).map(|s| s.as_str()).unwrap_or("");

    let cfg_dir = Path::new(game_arg).join("config");
    let _ = fs::create_dir_all(&cfg_dir);
    let cores = std::thread::available_parallelism().map(|n| n.get()).unwrap_or(4);
    let chunk_threads = compute_chunk_threads(cores);
    let is_low_hw = cores <= 4 || gpu_class == "integrated_weak";

    let mut written: Vec<String> = Vec::new();

    let mut write_if_needed = |filename: &str, content: String| {
        let target = cfg_dir.join(filename);
        if overwrite || !target.exists() {
            if target.is_file() {
                let bak = cfg_dir.join(format!("{}.orig.bak", filename));
                if !bak.exists() {
                    let _ = fs::copy(&target, &bak);
                }
            }
            if write_atomic(&target, &content) {
                written.push(filename.to_string());
            }
        }
    };

    let render_ahead = if gpu_class == "dedicated_high" { 0 } else { 2 };
    write_if_needed(
        "sodium-options.json",
        serde_json::to_string_pretty(&json!({
            "quality": { "weather_quality": "FAST", "leaves_quality": "FAST", "cloud_quality": "OFF", "enable_vignette": false },
            "advanced": {
                "enable_memory_tracing": false,
                "use_advanced_staging_buffers": true,
                "use_persistent_mapping": true,
                "cpu_render_ahead_limit": render_ahead,
                "chunk_memory_allocator": "ASYNC",
                "allow_direct_memory_access": true
            },
            "performance": {
                "chunk_builder_threads": chunk_threads,
                "always_defer_chunk_updates_v2": true,
                "animate_only_visible_textures": true,
                "use_entity_culling": true,
                "use_fog_occlusion": true,
                "use_block_face_culling": true,
                "use_compact_vertex_format": true,
                "use_no_error_gl_context": true,
                "use_translucent_face_sorting": false
            }
        })).unwrap_or_default(),
    );

    write_if_needed(
        "immediatelyfast.json",
        serde_json::to_string_pretty(&json!({
            "font_atlas_resizing": true,
            "map_atlas_generation": true,
            "hud_batching": true,
            "fast_text_lookup": true,
            "fast_buffer_upload": true,
            "avoid_redundant_framebuffer_switching": true,
            "experimental_sign_text_buffering": true,
            "experimental_screen_batching": true,
            "experimental_disable_error_checking": true,
            "dont_add_info_into_debug_hud": true
        })).unwrap_or_default(),
    );

    write_if_needed(
        "entityculling.json",
        serde_json::to_string_pretty(&json!({
            "configVersion": 6,
            "tracingDistance": if is_low_hw { 24 } else { 32 },
            "debugMode": false,
            "sleepDelay": 1,
            "hitboxLimit": if is_low_hw { 24 } else { 32 },
            "skipBlockEntityCulling": false,
            "skipEntityCulling": false,
            "tickCulling": true
        })).unwrap_or_default(),
    );

    write_if_needed(
        "dynamic_fps.json",
        serde_json::to_string_pretty(&json!({
            "enabled": true,
            "uncap_menu_frame_rate": true,
            "states": {
                "hovered": { "frame_rate_target": 0, "run_garbage_collector": false },
                "unfocused": { "frame_rate_target": 15, "run_garbage_collector": false },
                "abandoned": { "frame_rate_target": 10, "run_garbage_collector": false },
                "hidden": { "frame_rate_target": 1, "run_garbage_collector": false }
            }
        })).unwrap_or_default(),
    );

    write_if_needed(
        "vulkanmod_settings.json",
        serde_json::to_string_pretty(&json!({
            "frameQueueSize": if gpu_class == "dedicated_high" { 2 } else { 3 },
            "indirectDraw": true,
            "uniqueOpaqueLayer": true,
            "backfaceCulling": true,
            "advCulling": if is_low_hw { 2 } else { 1 },
            "entityCulling": true,
            "guiOptimizations": true,
            "vsync": false,
            "fpsLimit": 260,
            "windowMode": 0
        })).unwrap_or_default(),
    );

    write_if_needed(
        "memoryleakfix.json",
        serde_json::to_string_pretty(&json!({ "active": true, "fixBiomeTemperature": true })).unwrap_or_default(),
    );

    write_if_needed(
        "particle_core.json",
        serde_json::to_string_pretty(&json!({
            "reduceAllChance": if is_low_hw { 0.15 } else { 0.0 },
            "disableParticles": false,
            "byTypeReductions": {},
            "cullUnderwaterParticles": true,
            "optimizeParticleRendering": true
        })).unwrap_or_default(),
    );

    write_if_needed(
        "clumps.json",
        serde_json::to_string_pretty(&json!({ "radius": 3.5, "enabled": true })).unwrap_or_default(),
    );

    if gpu_vendor == "nvidia" {
        write_if_needed(
            "nvidium-config.json",
            serde_json::to_string_pretty(&json!({
                "enable_nvidium": true,
                "automatic_memory": true,
                "max_geometry_memory": if gpu_class == "dedicated_high" { 2048 } else { 1024 },
                "async_bfs": true,
                "translucency_sorting_level": "NONE",
                "region_keep_distance": 32
            })).unwrap_or_default(),
        );
    }

    write_if_needed(
        "badoptimizations.txt",
        "# BadOptimizations configuration\nenable_lightmap_caching: true\nlightmap_time_change_needed_for_update: 80\nenable_sky_color_caching: true\nskycolor_time_change_needed_for_update: 3\nenable_debug_renderer_disable_if_not_needed: true\nenable_particle_manager_optimization: true\nenable_toast_optimizations: true\nenable_sky_angle_caching_in_worldrenderer: true\nenable_entity_renderer_caching: true\nenable_block_entity_renderer_caching: true\nenable_entity_flag_caching: true\nenable_remove_redundant_fov_calculations: true\nenable_remove_tutorial_if_not_demo: true\nshow_f3_text: true\nignore_mod_incompatibilities: false\nlog_config: true\nconfig_version: 4\n".to_string(),
    );

    write_if_needed(
        "exordium.json",
        serde_json::to_string_pretty(&json!({
            "enabled": true,
            "fps": if is_low_hw { 20 } else { 30 },
            "custom_gui_fps": true,
            "hotbar": true,
            "experience_bar": true,
            "boss_bar": true,
            "scoreboard": true,
            "chat": true,
            "player_list": true
        })).unwrap_or_default(),
    );

    write_if_needed(
        "enhancedblockentities.json",
        serde_json::to_string_pretty(&json!({
            "render_enhanced_chests": true,
            "render_enhanced_signs": true,
            "render_enhanced_bells": true,
            "render_enhanced_beds": true,
            "render_enhanced_shulker_boxes": true,
            "render_enhanced_decorated_pots": true,
            "chest_ao": false,
            "sign_ao": false
        })).unwrap_or_default(),
    );

    write_if_needed(
        "cullleaves.json",
        serde_json::to_string_pretty(&json!({ "enabled": true, "cullRoots": true })).unwrap_or_default(),
    );

    write_if_needed(
        "noisium.json",
        serde_json::to_string_pretty(&json!({ "enabled": true, "noisiumChunkPopulation": true })).unwrap_or_default(),
    );

    write_if_needed(
        "ferritecore-mixin.properties",
        "# Astren Client Rust — FerriteCore\nreplaceNeighborLookup=true\nreplacePropertyMap=true\ncacheMultipartPredicates=true\nmodelSides=true\nthreadedAnvilChunkStorage=true\n".to_string(),
    );

    write_if_needed(
        "lithium.properties",
        "# Astren Client Rust — Lithium\nmixin.ai.poi=true\nmixin.alloc.chunk_random=true\nmixin.block.hopper=true\nmixin.chunk.palette=true\nmixin.entity.collisions=true\nmixin.math.fast_util=true\n".to_string(),
    );

    write_if_needed(
        "modernfix-mixins.properties",
        "# Astren Client Rust — ModernFix\nmixin.perf.dynamic_resources=true\nmixin.perf.faster_item_rendering=true\nmixin.perf.blast_search_trees=true\nmixin.perf.deduplicate_location=true\nmixin.perf.compact_bit_storage=true\nmixin.perf.clear_mixin_classinfo=true\nmixin.perf.state_definition_construct=true\nmixin.perf.thread_priorities=false\n".to_string(),
    );

    println!(
        "{}",
        json!({
            "tuned_count": written.len(),
            "files": written,
            "chunk_builder_threads": chunk_threads,
            "engine": "rust"
        })
    );
}
