"""路由汇总：handler 按域拆到同目录，这里按原顺序挂到 app 上。"""

import os

from aiohttp import web

from ..core.paths import API_PREFIX, _FRONTEND_DIST

from .settings import (
    get_settings, get_fab_position, get_keymap, save_keymap,
    save_fab_position, save_prefs,
)
from .agent import (
    list_sessions, create_session, get_session, save_session, delete_session,
    get_agent_config, save_agent_config, list_models, agent_chat, agent_tool_result,
    stop_agent_task, save_canvas_snapshot, get_canvas_snapshot,
    list_skills, install_skill, commit_skill, delete_skill, get_skill_detail,
    get_skill_file, update_skill,
)
from .workflows import (
    list_workflows, reorder_workflows, get_workflow, save_workflow, delete_workflow,
    get_fields, save_fields, get_workflow_ui, save_workflow_ui,
    set_workflow_enabled, set_all_workflows_enabled, native_sync_status, native_sync_run,
    open_workflows_folder,
)
from .library import (
    list_assets, asset_thumb, asset_meta, delete_assets, property_tree,
    property_assets, property_thumb, property_file, property_add, property_upload,
    property_folder, property_rename, property_remove, property_use, list_prompts,
    add_prompt, rename_prompt, reorder_prompts, delete_prompt,
)
from .media import (
    upload_media, delete_media, package_media,
)
from .custom_bg import (
    get_custom_bg, custom_bg_file, upload_custom_bg, delete_custom_bg,
    save_custom_bg_adjust,
)
from .canvases import (
    list_canvases, create_canvas, get_canvas, save_canvas, delete_canvases,
)
from .comfy import (
    list_loras, list_node_inputs, execute_workflow, prompt_result, abort_prompt,
    queue_history, free_memory, system_stats,
)
from .timeline import (
    timeline_export_start, timeline_export_status, timeline_export_cancel,
)
from .translate import (
    get_translate_config, save_translate_config, translate_text,
)
from .update import (
    check_update, apply_update,
)


def register(app):
    if os.path.isdir(_FRONTEND_DIST):
        app.add_routes([web.static("/infinite_canvas/app", _FRONTEND_DIST)])

    app.add_routes(
        [
            web.get(f"{API_PREFIX}/settings", get_settings),
            web.get(f"{API_PREFIX}/fab-position", get_fab_position),
            web.post(f"{API_PREFIX}/fab-position", save_fab_position),
            web.get(f"{API_PREFIX}/keymap", get_keymap),
            web.post(f"{API_PREFIX}/keymap", save_keymap),
            web.post(f"{API_PREFIX}/settings/prefs", save_prefs),
            web.get(f"{API_PREFIX}/agent/config", get_agent_config),
            web.post(f"{API_PREFIX}/agent/config", save_agent_config),
            web.post(f"{API_PREFIX}/agent/models", list_models),
            web.post(f"{API_PREFIX}/agent/chat", agent_chat),
            web.post(f"{API_PREFIX}/agent/stop", stop_agent_task),
            web.post(f"{API_PREFIX}/agent/tool-result", agent_tool_result),
            web.get(f"{API_PREFIX}/agent/sessions", list_sessions),
            web.post(f"{API_PREFIX}/agent/sessions", create_session),
            web.get(f"{API_PREFIX}/agent/sessions/{{session_id}}", get_session),
            web.put(f"{API_PREFIX}/agent/sessions/{{session_id}}", save_session),
            web.delete(f"{API_PREFIX}/agent/sessions/{{session_id}}", delete_session),
            web.post(f"{API_PREFIX}/agent/canvas", save_canvas_snapshot),
            web.get(f"{API_PREFIX}/agent/canvas", get_canvas_snapshot),
            web.get(f"{API_PREFIX}/agent/skills", list_skills),
            web.post(f"{API_PREFIX}/agent/skills/install", install_skill),
            web.post(f"{API_PREFIX}/agent/skills/commit", commit_skill),
            web.get(f"{API_PREFIX}/agent/skills/{{skill_id}}", get_skill_detail),
            web.get(f"{API_PREFIX}/agent/skills/{{skill_id}}/file", get_skill_file),
            web.patch(f"{API_PREFIX}/agent/skills/{{skill_id}}", update_skill),
            web.delete(f"{API_PREFIX}/agent/skills/{{skill_id}}", delete_skill),
            web.get(f"{API_PREFIX}/workflows", list_workflows),
            web.post(f"{API_PREFIX}/workflows", save_workflow),
            web.put(f"{API_PREFIX}/workflows/order", reorder_workflows),
            web.get(f"{API_PREFIX}/library/assets", list_assets),
            web.get(f"{API_PREFIX}/library/thumb", asset_thumb),
            web.get(f"{API_PREFIX}/library/meta", asset_meta),
            web.post(f"{API_PREFIX}/library/delete", delete_assets),
            web.get(f"{API_PREFIX}/library/property/tree", property_tree),
            web.get(f"{API_PREFIX}/library/property/assets", property_assets),
            web.get(f"{API_PREFIX}/library/property/thumb", property_thumb),
            web.get(f"{API_PREFIX}/library/property/file", property_file),
            web.post(f"{API_PREFIX}/library/property/add", property_add),
            web.post(f"{API_PREFIX}/library/property/upload", property_upload),
            web.post(f"{API_PREFIX}/library/property/folder", property_folder),
            web.post(f"{API_PREFIX}/library/property/rename", property_rename),
            web.post(f"{API_PREFIX}/library/property/remove", property_remove),
            web.post(f"{API_PREFIX}/library/property/use", property_use),
            web.get(f"{API_PREFIX}/library/prompts", list_prompts),
            web.post(f"{API_PREFIX}/library/prompts", add_prompt),
            web.post(f"{API_PREFIX}/library/prompts/order", reorder_prompts),
            web.patch(f"{API_PREFIX}/library/prompts/{{entry_id}}", rename_prompt),
            web.delete(f"{API_PREFIX}/library/prompts/{{entry_id}}", delete_prompt),
            web.get(f"{API_PREFIX}/workflows/{{name}}", get_workflow),
            web.delete(f"{API_PREFIX}/workflows/{{name}}", delete_workflow),
            web.get(f"{API_PREFIX}/workflows/{{name}}/fields", get_fields),
            web.put(f"{API_PREFIX}/workflows/{{name}}/fields", save_fields),
            web.get(f"{API_PREFIX}/workflows/{{name}}/ui", get_workflow_ui),
            web.post(f"{API_PREFIX}/workflows/ui-save", save_workflow_ui),
            web.put(f"{API_PREFIX}/workflows/{{name}}/enabled", set_workflow_enabled),
            web.put(f"{API_PREFIX}/workflows-enabled-all", set_all_workflows_enabled),
            web.get(f"{API_PREFIX}/native-sync/status", native_sync_status),
            web.post(f"{API_PREFIX}/native-sync/run", native_sync_run),
            web.post(f"{API_PREFIX}/open-workflows-folder", open_workflows_folder),
            web.get(f"{API_PREFIX}/custom-bg", get_custom_bg),
            web.get(f"{API_PREFIX}/custom-bg/file", custom_bg_file),
            web.post(f"{API_PREFIX}/custom-bg", upload_custom_bg),
            web.post(f"{API_PREFIX}/custom-bg/adjust", save_custom_bg_adjust),
            web.delete(f"{API_PREFIX}/custom-bg", delete_custom_bg),
            web.post(f"{API_PREFIX}/media", upload_media),
            web.delete(f"{API_PREFIX}/media/{{filename}}", delete_media),
            web.get(f"{API_PREFIX}/loras", list_loras),
            web.get(f"{API_PREFIX}/node-inputs", list_node_inputs),
            web.post(f"{API_PREFIX}/package", package_media),
            web.get(f"{API_PREFIX}/canvases", list_canvases),
            web.post(f"{API_PREFIX}/canvases", create_canvas),
            web.post(f"{API_PREFIX}/canvases/delete", delete_canvases),
            web.get(f"{API_PREFIX}/canvases/{{canvas_id}}", get_canvas),
            web.put(f"{API_PREFIX}/canvases/{{canvas_id}}", save_canvas),
            web.post(f"{API_PREFIX}/execute", execute_workflow),
            web.get(f"{API_PREFIX}/prompts/{{prompt_id}}", prompt_result),
            web.post(f"{API_PREFIX}/queue/abort", abort_prompt),
            web.get(f"{API_PREFIX}/queue/history", queue_history),
            web.post(f"{API_PREFIX}/free", free_memory),
            web.get(f"{API_PREFIX}/system-stats", system_stats),
            web.get(f"{API_PREFIX}/translate/config", get_translate_config),
            web.post(f"{API_PREFIX}/translate/config", save_translate_config),
            web.post(f"{API_PREFIX}/translate", translate_text),
            web.post(f"{API_PREFIX}/timeline/export", timeline_export_start),
            web.get(f"{API_PREFIX}/timeline/export/{{job_id}}", timeline_export_status),
            web.post(
                f"{API_PREFIX}/timeline/export/{{job_id}}/cancel", timeline_export_cancel
            ),
            web.get(f"{API_PREFIX}/update/check", check_update),
            web.post(f"{API_PREFIX}/update/apply", apply_update),
        ]
    )
