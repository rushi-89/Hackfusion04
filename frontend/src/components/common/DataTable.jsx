// columns: [{ key, header, render?(row), className?, hideOnMobile? }]
function DataTable({ columns, rows, rowKey = "id", onRowClick, emptyMessage = "No records found" }) {
    if (!rows.length) {
        return <p className="py-10 text-center text-sm text-slate-500">{emptyMessage}</p>;
    }

    return (
        <div className="overflow-x-auto">
            <table className="w-full min-w-[640px] text-left text-sm">
                <thead>
                    <tr className="border-b border-beige text-xs uppercase tracking-wide text-slate-500">
                        {columns.map((c) => (
                            <th key={c.key} className={`px-4 py-3 font-semibold ${c.className || ""}`}>
                                {c.header}
                            </th>
                        ))}
                    </tr>
                </thead>
                <tbody>
                    {rows.map((row) => (
                        <tr
                            key={row[rowKey]}
                            onClick={onRowClick ? () => onRowClick(row) : undefined}
                            className={`border-b border-beige/60 last:border-0 transition-colors duration-150 hover:bg-cream/45 focus-within:bg-cream/60 ${onRowClick ? "cursor-pointer hover:bg-cream/70" : ""}`}
                        >
                            {columns.map((c) => (
                                <td key={c.key} className={`px-4 py-3.5 align-middle ${c.className || ""}`}>
                                    {c.render ? c.render(row) : row[c.key]}
                                </td>
                            ))}
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}

export default DataTable;
