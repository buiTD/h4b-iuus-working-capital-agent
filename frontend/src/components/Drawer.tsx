import { ReactNode, useEffect, useId, useRef } from "react";
import { X } from "lucide-react";

export default function Drawer({ title, children, onClose }: {
  title: string;
  children: ReactNode;
  onClose: () => void;
}) {
  const panel = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = panel.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);

  return (
    <dialog
      ref={panel}
      className="workspace-drawer"
      aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}
    >
      <div className="drawer-body">
        <div className="drawer-heading">
          <h2 id={titleId}>{title}</h2>
          <button type="button" className="icon-button btn-secondary" onClick={onClose} aria-label="Đóng">
            <X size={18} />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
