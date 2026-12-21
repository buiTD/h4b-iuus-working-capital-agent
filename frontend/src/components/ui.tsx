import { ReactNode, useCallback, useRef } from "react";
import { ApiError, fmtVnd, fmtVndFull } from "../api";
import { LabelDef, Tone } from "../labels";

/**
 * Guards async results against races: only the most recent request may write state
 * (e.g. when the RM switches SME while a previous analysis is still loading).
 */
export function useRequestGuard() {
  const ref = useRef(0);
  const next = useCallback(() => ++ref.current, []);
  const isCurrent = useCallback((ticket: number) => ticket === ref.current, []);
  const cancel = useCallback(() => {
    ref.current += 1;
  }, []);
  return { next, isCurrent, cancel };
}

export function Spinner({ label }: { label?: string }) {
  return (
    <span className="spinner-wrap" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" />
      {label && <span>{label}</span>}
    </span>
  );
}

export function Badge({ tone = "neutral", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return (
    <span className={`badge ${tone}`} title={title}>
      {children}
    </span>
  );
}

export function LabelBadge({ def, code }: { def: LabelDef; code?: string | null }) {
  return (
    <Badge tone={def.tone} title={code ?? undefined}>
      {def.label}
    </Badge>
  );
}

/** Compact VND amount with the exact figure in a tooltip. */
export function Money({ value, precision }: { value: number | null | undefined; precision?: number }) {
  return <span title={fmtVndFull(value)}>{fmtVnd(value, precision)}</span>;
}

interface MetricProps {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  tone?: Tone;
}

export function Metric({ label, value, hint, tone = "neutral" }: MetricProps) {
  return (
    <div className={`metric tone-${tone}`}>
      <div className="metric-label">{label}</div>
      <div className="metric-value">{value}</div>
      {hint && <div className="metric-hint">{hint}</div>}
    </div>
  );
}

interface ScreenHeaderProps {
  step: number;
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
}

export function ScreenHeader({ step, title, description, actions }: ScreenHeaderProps) {
  return (
    <div className="screen-header">
      <div>
        <div className="eyebrow">Bước {step} / 6</div>
        <h2>{title}</h2>
        {description && <p className="muted">{description}</p>}
      </div>
      {actions && <div className="screen-actions">{actions}</div>}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty-state">
      <div className="empty-icon" aria-hidden="true">
        ⌁
      </div>
      <strong>{title}</strong>
      {children && <div className="muted">{children}</div>}
    </div>
  );
}

export function Notice({
  tone = "info",
  title,
  children,
  action,
}: {
  tone?: Tone;
  title?: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className={`notice ${tone}`} role={tone === "danger" ? "alert" : undefined}>
      <div className="notice-body">
        {title && <strong className="notice-title">{title}</strong>}
        {children && <div>{children}</div>}
      </div>
      {action && <div className="notice-action">{action}</div>}
    </div>
  );
}

/** Turns API / network errors into a message an RM can act on. */
export function describeError(error: unknown): { title: string; detail: string; consent: boolean } {
  if (error instanceof ApiError) {
    const raw = error.message.replace(/^\d+:\s*/, "");
    switch (error.code) {
      case "CONSENT_REQUIRED":
        return {
          title: "Khách hàng chưa đồng ý chia sẻ dữ liệu",
          detail: "Ghi nhận sự đồng ý của khách hàng ở Bước 1 để tiếp tục.",
          consent: true,
        };
      case "SME_NOT_FOUND":
        return {
          title: "Không tìm thấy hồ sơ SME",
          detail: "Kiểm tra lại mã hồ sơ (ví dụ SME0009).",
          consent: false,
        };
      case "CROSS_CUSTOMER_ACCESS_DENIED":
        return {
          title: "Phiên review không thuộc hồ sơ đang mở",
          detail: "Hãy tạo phiên mới cho hồ sơ hiện tại.",
          consent: false,
        };
      case "REVIEW_WORKFLOW_ERROR": {
        const titles: Record<string, string> = {
          BANNED_PHRASE: "Nội dung chứa ngôn từ ngụ ý phê duyệt khoản vay",
          REASON_REQUIRED: "Cần nhập lý do",
          NO_CHANGE: "Không có thay đổi để lưu",
          FOUR_EYES: "Cần một RM khác phê duyệt",
          NOT_FOUND: "Không tìm thấy phiên review",
          NOT_PUBLISHED: "Chưa có bản tư vấn đã gửi khách",
        };
        return { title: titles[error.reasonCode] ?? "Thao tác chưa hợp lệ ở trạng thái hiện tại", detail: raw, consent: false };
      }
      case "DATASET_CONFIG_ERROR":
        return {
          title: "Máy chủ chưa cấu hình dữ liệu",
          detail: "Kiểm tra biến môi trường H4B_DATA_DB trên máy chủ API.",
          consent: false,
        };
      default:
        break;
    }
    if (error.status === 422) return { title: "Dữ liệu nhập chưa hợp lệ", detail: raw, consent: false };
    if (error.status >= 500) {
      return {
        title: "Không kết nối được máy chủ phân tích",
        detail: "Kiểm tra API (cổng 8000) đã chạy chưa rồi thử lại.",
        consent: false,
      };
    }
    return { title: "Không thực hiện được yêu cầu", detail: raw, consent: false };
  }
  if (error instanceof TypeError) {
    return {
      title: "Không kết nối được máy chủ phân tích",
      detail: "Kiểm tra API (cổng 8000) đã chạy chưa rồi thử lại.",
      consent: false,
    };
  }
  return { title: "Đã xảy ra lỗi", detail: String(error), consent: false };
}

export function ErrorNotice({
  error,
  onGoConsent,
}: {
  error: unknown;
  onGoConsent?: () => void;
}) {
  if (!error) return null;
  const info = describeError(error);
  return (
    <Notice
      tone="danger"
      title={info.title}
      action={
        info.consent && onGoConsent ? (
          <button type="button" className="btn-secondary" onClick={onGoConsent}>
            Tới Bước 1
          </button>
        ) : undefined
      }
    >
      {info.detail}
    </Notice>
  );
}
