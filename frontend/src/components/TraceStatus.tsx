import { ExternalLink, Activity } from "lucide-react";
import type { RunTracing } from "../types";
import { safeTraceUrl } from "../lib/runTimeline";
import "../styles/tracing.css";

export function TraceStatus({ tracing }: { tracing?: RunTracing }) {
  if (!tracing) return null;
  const enabled = tracing.status === "enabled";
  const provider = tracing.provider === "langfuse" ? "Langfuse" : "OpenAI";
  const url = enabled
    ? safeTraceUrl(tracing.provider, tracing.trace_id, tracing.url)
    : null;
  return (
    <div
      className="run-tracing"
      data-tracing-status={tracing.status}
      data-tracing-provider={tracing.provider}
    >
      <Activity size={14} aria-hidden="true" />
      {url ? (
        <a
          href={url}
          target="_blank"
          rel="noopener noreferrer"
          title={`使用有权限的 ${provider} 项目账号查看；追踪上传可能稍有延迟`}
        >
          查看 {provider} 追踪
          <ExternalLink size={12} aria-hidden="true" />
        </a>
      ) : (
        <span
          title={enabled ? "已配置追踪采集，尚未配置项目查看链接" : undefined}
        >
          {provider}{" "}
          {tracing.status === "missing_key"
            ? "未配置"
            : tracing.status === "unavailable"
              ? "暂不可用"
              : enabled
                ? "追踪已启用"
                : "追踪未启用"}
        </span>
      )}
      {enabled && (
        <span className="run-tracing-detail">
          正文采集：{tracing.sensitive_data ? "开启" : "关闭"}
        </span>
      )}
    </div>
  );
}
