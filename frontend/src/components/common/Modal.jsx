import { useEffect } from "react";
import { X } from "lucide-react";

function Modal({ open, title, onClose, children, footer, size = "md" }) {
    useEffect(() => {
        if (!open) return undefined;
        const onKey = (e) => e.key === "Escape" && onClose();
        document.addEventListener("keydown", onKey);
        return () => document.removeEventListener("keydown", onKey);
    }, [open, onClose]);

    if (!open) return null;

    const width = size === "lg" ? "max-w-2xl" : "max-w-lg";

    return (
        <div className="fixed inset-0 z-[60] flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label={title}>
            <div className="absolute inset-0 bg-black/40" onClick={onClose} />
            <div className={`ui-dialog-enter relative max-h-[90vh] w-full overflow-y-auto rounded-2xl bg-white shadow-xl ${width}`}>
                <div className="sticky top-0 flex items-center justify-between border-b border-beige bg-white px-6 py-4">
                    <h3 className="text-base font-bold text-slate-800">{title}</h3>
                    <button onClick={onClose} aria-label="Close" className="rounded-lg p-1.5 text-slate-500 transition hover:bg-cream focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2 active:scale-95">
                        <X size={18} />
                    </button>
                </div>
                <div className="p-6">{children}</div>
                {footer && <div className="flex justify-end gap-3 border-t border-beige px-6 py-4">{footer}</div>}
            </div>
        </div>
    );
}

export default Modal;
