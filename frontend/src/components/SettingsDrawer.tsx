import { useEffect, useState } from "react";
import { CheckCircle2, Eye, EyeOff, Lock, Server, ShieldAlert, X, XCircle } from "lucide-react";
import type { LLMSettingsView, PrivacyStatus } from "../types";
import { testLLMConnection, updateLLMSettings } from "../api/client";

interface SettingsDrawerProps {
  open: boolean;
  initialSettings: LLMSettingsView | null;
  privacyStatus: PrivacyStatus | null;
  onClose: () => void;
  onSaved: (settings: LLMSettingsView, status: PrivacyStatus) => void;
}

const PROVIDER_PRESETS = [
  {
    id: "gateway",
    label: "自定义兼容网关",
    baseUrl: "",
    modelName: "gpt-4o-mini",
  },
  {
    id: "deepseek",
    label: "DeepSeek",
    baseUrl: "https://api.deepseek.com/v1",
    modelName: "deepseek-chat",
  },
  {
    id: "qwen",
    label: "通义千问",
    baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    modelName: "qwen-plus",
  },
  {
    id: "siliconflow",
    label: "硅基流动",
    baseUrl: "https://api.siliconflow.cn/v1",
    modelName: "Qwen/Qwen2.5-7B-Instruct",
  },
  {
    id: "glm",
    label: "智谱 GLM",
    baseUrl: "https://open.bigmodel.cn/api/paas/v4",
    modelName: "glm-4-flash",
  },
  {
    id: "openrouter",
    label: "OpenRouter",
    baseUrl: "https://openrouter.ai/api/v1",
    modelName: "openai/gpt-4o-mini",
  },
] as const;

export function SettingsDrawer({
  open,
  initialSettings,
  privacyStatus,
  onClose,
  onSaved,
}: SettingsDrawerProps) {
  const [mode, setMode] = useState<"offline" | "ollama" | "openai">("offline");
  const [baseUrl, setBaseUrl] = useState("http://127.0.0.1:11434/v1");
  const [apiKey, setApiKey] = useState("");
  const [showKey, setShowKey] = useState(false);
  const [modelName, setModelName] = useState("qwen2.5:7b");
  const [detectedModels, setDetectedModels] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);

  useEffect(() => {
    if (open && initialSettings) {
      setMode(initialSettings.mode);
      setBaseUrl(initialSettings.api_base_url);
      setModelName(initialSettings.model_name);
      setApiKey("");
      setShowKey(false);
      setDetectedModels([]);
      setTestResult(null);
    }
  }, [open, initialSettings]);

  if (!open) return null;

  const persistSettings = async () => {
    const resp = await updateLLMSettings({
      mode,
      api_base_url: baseUrl,
      api_key: apiKey.trim() ? apiKey.trim() : null,
      model_name: modelName,
    });
    setBaseUrl(resp.llm_settings.api_base_url);
    setModelName(resp.llm_settings.model_name);
    setApiKey("");
    onSaved(resp.llm_settings, resp.privacy_status);
    return resp;
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      const resp = await persistSettings();
      setTestResult({
        ok: true,
        message: resp.persisted
          ? "设置已保存并写入本地 .env，下次启动无需重填。"
          : "设置已保存并立即生效。",
      });
    } catch (err) {
      setTestResult({ ok: false, message: (err as Error).message });
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setTesting(true);
    setDetectedModels([]);
    try {
      await persistSettings();
      const res = await testLLMConnection();
      if (res.normalized_base_url) {
        setBaseUrl(res.normalized_base_url);
      }
      if (res.ok && res.models && res.models.length > 0) {
        setDetectedModels(res.models);
      }
      setTestResult({ ok: res.ok, message: res.message });
    } catch (err) {
      setTestResult({ ok: false, message: (err as Error).message });
    } finally {
      setTesting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-[#0f172a]/35">
      <div className="flex h-full w-full max-w-[440px] flex-col border-l border-[#C9D3DF] bg-white">
        <div className="flex h-[42px] shrink-0 items-center justify-between border-b border-[#0d2e56] bg-[#124076] px-4 text-white">
          <h2 className="text-[13px] font-semibold">系统安全与模型端点配置</h2>
          <button
            type="button"
            onClick={onClose}
            className="rounded-[2px] p-1 text-white/80 hover:bg-white/15 hover:text-white"
            aria-label="关闭设置抽屉"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="his-scroll flex-1 space-y-4 overflow-y-auto p-4 text-[12px]">
          {privacyStatus ? (
            <div
              className={`rounded-[2px] border p-2.5 text-[11.5px] ${
                privacyStatus.data_leaves_machine
                  ? "border-[#B45309]/40 bg-[#fffbeb] text-[#78350F]"
                  : "border-[#1B7A56]/40 bg-[#ecfdf5] text-[#14532d]"
              }`}
            >
              <div className="font-semibold">当前安全级别：{privacyStatus.label}</div>
              <p className="mt-0.5 opacity-90">
                系统严格执行「AI 只规划不算数」，仅发送字段统计画像，严禁外传患者原始行记录。
              </p>
            </div>
          ) : null}

          <div className="space-y-2">
            <label className="block text-[11.5px] font-semibold text-[#334155]">
              规划引擎模式
            </label>
            {[
              {
                id: "offline" as const,
                title: "纯协议离线模式",
                desc: "零网络请求，使用内置中文统计协议匹配规则，无密钥即可完整运行。",
                icon: Lock,
              },
              {
                id: "ollama" as const,
                title: "本地 Ollama / vLLM 零外泄模式",
                desc: "连接本机或院内局域网端点，数据全程不出内网。",
                icon: Server,
              },
              {
                id: "openai" as const,
                title: "云端 / 兼容网关 API（OpenAI 兼容）",
                desc: "兼容 DeepSeek、通义千问、智谱 GLM、硅基流动、OpenRouter 及标准 OpenAI 兼容 API 网关。",
                icon: ShieldAlert,
              },
            ].map((item) => {
              const Icon = item.icon;
              const active = mode === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    setMode(item.id);
                    setDetectedModels([]);
                    setTestResult(null);
                    if (item.id === "ollama") {
                      setBaseUrl("http://127.0.0.1:11434/v1");
                      setModelName("qwen2.5:7b");
                    } else if (item.id === "openai") {
                      if (!baseUrl.trim() || baseUrl.includes("127.0.0.1:11434")) {
                        setBaseUrl("https://api.deepseek.com/v1");
                        setModelName("deepseek-chat");
                      }
                    }
                  }}
                  className={`flex w-full items-start gap-2.5 rounded-[2px] border p-2.5 text-left ${
                    active
                      ? "border-[#16599C] bg-[#EDF2F7]"
                      : "border-[#C9D3DF] bg-white hover:bg-[#F5F7FA]"
                  }`}
                >
                  <Icon
                    className={`mt-0.5 h-4 w-4 shrink-0 ${
                      active ? "text-[#124076]" : "text-[#64748B]"
                    }`}
                  />
                  <div>
                    <div className="font-semibold text-[#0F172A]">{item.title}</div>
                    <div className="mt-0.5 text-[11px] text-[#475569]">{item.desc}</div>
                  </div>
                </button>
              );
            })}
          </div>

          {mode !== "offline" ? (
            <div className="space-y-3 rounded-[2px] border border-[#C9D3DF] bg-[#F8FAFC] p-3">
              {mode === "openai" ? (
                <div>
                  <label className="mb-1 block text-[11px] font-semibold text-[#334155]">
                    常用模型服务预设
                  </label>
                  <div className="flex flex-wrap gap-1">
                    {PROVIDER_PRESETS.map((preset) => {
                      const isActive =
                        preset.id === "gateway"
                          ? !PROVIDER_PRESETS.slice(1).some((p) => p.baseUrl === baseUrl)
                          : baseUrl === preset.baseUrl;
                      return (
                        <button
                          key={preset.id}
                          type="button"
                          onClick={() => {
                            setBaseUrl(preset.baseUrl);
                            setModelName(preset.modelName);
                            setDetectedModels([]);
                            setTestResult(null);
                          }}
                          className={`rounded-[2px] border px-2 py-0.5 text-[11px] font-medium ${
                            isActive
                              ? "border-[#16599C] bg-[#16599C] text-white"
                              : "border-[#C9D3DF] bg-white text-[#334155] hover:border-[#16599C]"
                          }`}
                        >
                          {preset.label}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ) : null}

              <div>
                <label className="mb-1 block text-[11px] font-semibold text-[#334155]">
                  API_BASE_URL
                </label>
                <input
                  type="text"
                  value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)}
                  placeholder={
                    mode === "ollama"
                      ? "http://127.0.0.1:11434/v1"
                      : "https://api.example.com/v1"
                  }
                  className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 font-mono text-[11.5px] outline-none focus:border-[#16599C]"
                />
                <p className="mt-1 text-[10.5px] text-[#64748B]">
                  支持直接粘贴根域名（自动补全 /v1）；保存后写入本地 .env。
                </p>
              </div>

              <div>
                <label className="mb-1 block text-[11px] font-semibold text-[#334155]">
                  API_KEY {mode === "ollama" ? "（本地 Ollama 可留空）" : ""}
                </label>
                <div className="relative">
                  <input
                    type={showKey ? "text" : "password"}
                    value={apiKey}
                    onChange={(e) => setApiKey(e.target.value)}
                    placeholder={
                      initialSettings?.api_key_configured
                        ? `已配置 (${initialSettings.api_key_masked})，留空保留`
                        : "sk-..."
                    }
                    className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white pl-2 pr-8 font-mono text-[11.5px] outline-none focus:border-[#16599C]"
                  />
                  <button
                    type="button"
                    onClick={() => setShowKey((prev) => !prev)}
                    className="absolute right-1.5 top-1/2 -translate-y-1/2 p-1 text-[#64748B] hover:text-[#124076]"
                    aria-label={showKey ? "隐藏 API Key" : "显示 API Key"}
                  >
                    {showKey ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                  </button>
                </div>
              </div>

              <div>
                <label className="mb-1 block text-[11px] font-semibold text-[#334155]">
                  MODEL_NAME
                </label>
                <input
                  type="text"
                  value={modelName}
                  onChange={(e) => setModelName(e.target.value)}
                  placeholder="gpt-4o-mini / deepseek-chat / qwen-plus"
                  className="h-[28px] w-full rounded-[2px] border border-[#C9D3DF] bg-white px-2 font-mono text-[11.5px] outline-none focus:border-[#16599C]"
                />
                {detectedModels.length > 0 ? (
                  <div className="mt-2">
                    <div className="mb-1 text-[10.5px] font-medium text-[#475569]">
                      检测到可用模型（点击填入）：
                    </div>
                    <div className="his-scroll flex max-h-24 flex-wrap gap-1 overflow-y-auto">
                      {detectedModels.map((m) => (
                        <button
                          key={m}
                          type="button"
                          onClick={() => setModelName(m)}
                          className={`rounded-[2px] border px-1.5 py-0.5 font-mono text-[10.5px] ${
                            modelName === m
                              ? "border-[#1B7A56] bg-[#ecfdf5] font-semibold text-[#1B7A56]"
                              : "border-[#C9D3DF] bg-white text-[#334155] hover:border-[#16599C]"
                          }`}
                        >
                          {m}
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>
            </div>
          ) : null}

          {testResult ? (
            <div
              className={`flex items-start gap-2 rounded-[2px] border px-2.5 py-2 text-[11.5px] ${
                testResult.ok
                  ? "border-[#1B7A56]/50 bg-[#ecfdf5] text-[#14532d]"
                  : "border-[#C03221]/50 bg-[#fef2f2] text-[#991b1b]"
              }`}
            >
              {testResult.ok ? (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#1B7A56]" />
              ) : (
                <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-[#C03221]" />
              )}
              <span className="break-words">{testResult.message}</span>
            </div>
          ) : null}
        </div>

        <div className="flex shrink-0 items-center justify-end gap-2 border-t border-[#C9D3DF] bg-[#F5F7FA] px-4 py-2.5">
          <button
            type="button"
            disabled={testing || saving}
            onClick={handleTest}
            className="h-[28px] rounded-[2px] border border-[#C9D3DF] bg-white px-3 text-[12px] font-medium text-[#334155] hover:bg-[#EDF2F7]"
          >
            {testing ? "探测中…" : "测试连通性"}
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={handleSave}
            className="h-[28px] rounded-[2px] bg-[#16599C] px-4 text-[12px] font-semibold text-white hover:bg-[#0F467E]"
          >
            {saving ? "保存中…" : "保存设置"}
          </button>
        </div>
      </div>
    </div>
  );
}
