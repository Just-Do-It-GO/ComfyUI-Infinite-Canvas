import { request } from "./client.js";

// 工作流接口返回的必须是 JSON；如果拿到空响应（比如服务没起来返回了 HTML 页面），
// 显式报错，调用方不用在 data 为 null 时各自兜底
async function workflowRequest(path, options) {
  const data = await request(path, options);
  if (data === null) throw new Error("接口无响应，请在 ComfyUI 中打开本页面");
  return data;
}

export function fetchWorkflows() {
  return workflowRequest("/workflows");
}

export function fetchWorkflow(name) {
  return workflowRequest(`/workflows/${encodeURIComponent(name)}`);
}

export function fetchWorkflowFields(name) {
  return workflowRequest(`/workflows/${encodeURIComponent(name)}/fields`);
}

export function saveWorkflowFields(name, fields, reset = false) {
  return workflowRequest(`/workflows/${encodeURIComponent(name)}/fields`, {
    method: "PUT",
    json: reset ? { fields, reset: true } : { fields },
  });
}

export function importWorkflow(name, workflow) {
  return workflowRequest("/workflows", { method: "POST", json: { name, workflow } });
}

export function reorderWorkflows(names) {
  return workflowRequest("/workflows/order", { method: "PUT", json: { names } });
}

export function deleteWorkflow(name) {
  return workflowRequest(`/workflows/${encodeURIComponent(name)}`, { method: "DELETE" });
}

export function setWorkflowEnabled(name, enabled) {
  return workflowRequest(`/workflows/${encodeURIComponent(name)}/enabled`, {
    method: "PUT",
    json: { enabled },
  });
}

export function fetchWorkflowUi(name) {
  return workflowRequest(`/workflows/${encodeURIComponent(name)}/ui`);
}

export function saveWorkflowUi(name, workflow) {
  return workflowRequest("/workflows/ui-save", {
    method: "POST",
    json: { name, workflow },
  });
}

export function openWorkflowsFolder() {
  return workflowRequest("/open-workflows-folder", { method: "POST" });
}

export function setAllWorkflowsEnabled(enabled) {
  return workflowRequest("/workflows-enabled-all", {
    method: "PUT",
    json: { enabled },
  });
}

export function fetchNativeSyncStatus() {
  return workflowRequest("/native-sync/status");
}

export function runNativeSync(config) {
  return workflowRequest("/native-sync/run", {
    method: "POST",
    json: config ? { config } : {},
  });
}

// 某个节点类型的输入定义（用于参数面板的下拉选项）
export function fetchNodeInputs(classType) {
  return workflowRequest(`/node-inputs?class_type=${encodeURIComponent(classType)}`);
}