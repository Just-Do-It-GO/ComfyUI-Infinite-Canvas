// 工作流列表缓存：新节点默认用列表里的第一个，配置页改顺序后自动失效重拉。
// 工作流列表顺序由「工作流配置」维护，新节点默认用列表里的第一个
import { fetchWorkflows } from "../../../shared/api/workflows.js";

let workflowNames = [];
let workflowsLoaded = false;

async function loadWorkflowNames(force = false) {
  if (workflowsLoaded && !force) return workflowNames;
  try {
    const data = await fetchWorkflows();
    workflowNames = (data.workflows || [])
      .filter((item) => item.enabled !== false)
      .map((item) => item.name);
  } catch {
    workflowNames = [];
  }
  workflowsLoaded = true;
  return workflowNames;
}

function defaultWorkflow() {
  return workflowNames[0] || "";
}

// agent 建节点前调用：确保工作流列表已加载，返回可用工作流名
async function ensureWorkflows() {
  await loadWorkflowNames(true);
  return workflowNames[0] || "";
}

// 配置页调整顺序后，下一次建节点直接用新顺序
if (typeof window !== "undefined") {
  window.addEventListener("infinite-canvas:workflows-changed", () => {
    loadWorkflowNames(true);
  });
}
loadWorkflowNames();

export { loadWorkflowNames, defaultWorkflow, ensureWorkflows };
