import { useId } from "react";

const BASE =
    "w-full rounded-xl border bg-white px-4 py-3 text-sm outline-none transition-colors duration-200 focus:border-sage focus:ring-2 focus:ring-sage/20 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-500 disabled:opacity-75";

function Field({ label, error, hint, htmlFor, required, children }) {
    return (
        <div className="form-field min-w-0">
            {label && (
                <label htmlFor={htmlFor} className="mb-2 block text-sm font-medium text-slate-700">
                    {label}
                    {required && <span className="text-red-500"> *</span>}
                </label>
            )}
            {children}
            {hint && !error && <p id={`${htmlFor}-hint`} className="mt-1.5 text-xs leading-5 text-slate-500">{hint}</p>}
            {error && <p id={`${htmlFor}-error`} className="mt-1.5 text-xs leading-5 text-red-600" role="alert">{error}</p>}
        </div>
    );
}

export function Input({ label, error, hint, icon: Icon, right, required, className = "", ...rest }) {
    const id = useId();
    return (
        <Field label={label} error={error} hint={hint} htmlFor={id} required={required}>
            <div className="relative">
                {Icon && (
                    <Icon size={17} className="pointer-events-none absolute left-4 top-1/2 -translate-y-1/2 text-slate-400" />
                )}
                <input
                    id={id}
                    className={`${BASE} ${error ? "border-red-300" : "border-beige"} ${Icon ? "pl-11" : ""} ${right ? "pr-12" : ""} ${className}`}
                    {...rest}
                    aria-invalid={error ? "true" : undefined}
                    aria-describedby={error ? `${id}-error` : hint ? `${id}-hint` : undefined}
                />
                {right && <div className="absolute right-3 top-1/2 -translate-y-1/2">{right}</div>}
            </div>
        </Field>
    );
}

export function Textarea({ label, error, hint, required, className = "", ...rest }) {
    const id = useId();
    return (
        <Field label={label} error={error} hint={hint} htmlFor={id} required={required}>
            <textarea
                id={id}
                className={`${BASE} resize-y ${error ? "border-red-300" : "border-beige"} ${className}`}
                {...rest}
                aria-invalid={error ? "true" : undefined}
                aria-describedby={error ? `${id}-error` : hint ? `${id}-hint` : undefined}
            />
        </Field>
    );
}

export function Select({ label, error, hint, required, options = [], placeholder, className = "", ...rest }) {
    const id = useId();
    return (
        <Field label={label} error={error} hint={hint} htmlFor={id} required={required}>
            <select
                id={id}
                className={`${BASE} ${error ? "border-red-300" : "border-beige"} ${className}`}
                {...rest}
                aria-invalid={error ? "true" : undefined}
                aria-describedby={error ? `${id}-error` : hint ? `${id}-hint` : undefined}
            >
                {placeholder && <option value="">{placeholder}</option>}
                {options.map((o) => (
                    <option key={o.value} value={o.value}>
                        {o.label}
                    </option>
                ))}
            </select>
        </Field>
    );
}
