import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileText, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Badge, Button, DataTable, Dialog, EmptyState, ErrorState, Icon, PageHeader, Section, Select, SkeletonRows, type Column } from "@/design";
import { api } from "@/lib/api";
import { ago, formatDateTime } from "@/lib/format";
import { useProject } from "@/lib/project";
import { useProjectNames } from "@/lib/queries";
import type { Preview, SilpDocument } from "@/lib/types";

export function Files() {
  const { current, projects } = useProject();
  const projectName = useProjectNames();
  const queries = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState<SilpDocument | null>(null);
  const [projectId, setProjectId] = useState("");
  const target = projectId || current?.id || projects[0]?.id || "";

  const docs = useQuery({
    queryKey: ["documents", current?.id ?? "all"],
    queryFn: () => api.get<SilpDocument[]>(`/documents${current ? `?project_id=${current.id}` : ""}`),
  });
  const upload = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.set("project_id", target);
      form.set("file", file);
      return api.upload<SilpDocument>("/documents", form);
    },
    onSuccess: () => void queries.invalidateQueries({ queryKey: ["documents"] }),
  });

  const columns: Column<SilpDocument>[] = [
    {
      key: "name",
      header: "File",
      render: (d) => (
        <span className="flex items-center gap-2">
          <Icon as={FileText} className="text-fg-3" />
          <span className="text-fg">{d.filename}</span>
          {d.version > 1 && <Badge className="num">v{d.version}</Badge>}
        </span>
      ),
      sortValue: (d) => d.filename.toLowerCase(),
    },
    { key: "kind", header: "Type", render: (d) => d.kind.toUpperCase(), sortValue: (d) => d.kind, mono: true },
    ...(current ? [] : [{ key: "project", header: "Project", render: (d: SilpDocument) => projectName(d.project_id), sortValue: (d: SilpDocument) => projectName(d.project_id) }]),
    { key: "added", header: "Added", align: "right", render: (d) => <span className="text-fg-2" title={formatDateTime(d.created_at)}>{ago(d.created_at)}</span>, sortValue: (d) => d.created_at },
    { key: "sha", header: "Checksum", align: "right", render: (d) => <span className="text-fg-3">{d.sha256.slice(0, 8)}</span>, mono: true },
  ];

  return (
    <>
      <PageHeader
        title="Files"
        subtitle="Documents uploaded to projects. Uploading the same file name again adds a new version."
        actions={
          <>
            {!current && projects.length > 1 && (
              <Select aria-label="Upload to project" value={target} onChange={(e) => setProjectId(e.target.value)} className="w-44">
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </Select>
            )}
            <input
              ref={input}
              type="file"
              hidden
              aria-label="Choose a file to upload"
              accept=".csv,.xlsx,.pdf"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) upload.mutate(file);
                e.target.value = "";
              }}
            />
            <Button variant="primary" loading={upload.isPending} disabled={!target} onClick={() => input.current?.click()}>
              <Icon as={Upload} /> Upload
            </Button>
          </>
        }
      />
      {upload.error && (
        <p role="alert" className="mb-4 text-sm text-danger">
          {upload.error.message}
        </p>
      )}
      <Section title="Documents">
        {docs.error ? (
          <ErrorState error={docs.error} onRetry={() => void docs.refetch()} />
        ) : (
          <DataTable
            label="Documents"
            columns={columns}
            rows={docs.data}
            loading={docs.isLoading}
            rowKey={(d) => d.id}
            onRowClick={setOpen}
            empty={<EmptyState icon={FileText} title="No files yet">Upload a bill of quantities (CSV, Excel or PDF) and Silp can read it.</EmptyState>}
          />
        )}
      </Section>
      {open && <PreviewDialog doc={open} onClose={() => setOpen(null)} />}
    </>
  );
}

function PreviewDialog({ doc, onClose }: { doc: SilpDocument; onClose: () => void }) {
  const preview = useQuery({ queryKey: ["preview", doc.id], queryFn: () => api.get<Preview>(`/artifacts/${doc.id}/preview`) });
  const [pdf, setPdf] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const isPdf = preview.data?.kind === "pdf";
  useEffect(() => {
    if (!isPdf) return;
    let url: string | null = null;
    let live = true;
    api
      .blobUrl(`/artifacts/${doc.id}`)
      .then((u) => {
        url = u;
        if (live) setPdf(u);
      })
      .catch((e: unknown) => live && setError(e instanceof Error ? e.message : "Could not load the PDF"));
    return () => {
      live = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [isPdf, doc.id]);

  const p = preview.data;
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={doc.filename} description={`${doc.kind.toUpperCase()} · version ${doc.version} · added ${formatDateTime(doc.created_at)}`}>
      <div className="space-y-3">
        {preview.isLoading && <SkeletonRows rows={4} />}
        {preview.error && <ErrorState error={preview.error} />}
        {p?.kind === "table" && (
          <div className="scroll-quiet max-h-80 overflow-auto rounded-md border border-line">
            <table aria-label="File preview" className="w-full border-collapse text-xs">
              <thead className="sticky top-0 bg-surface-2 text-left text-fg-3">
                <tr>
                  {p.columns?.map((c, i) => (
                    <th key={i} scope="col" className="h-7 px-2 font-normal whitespace-nowrap">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {p.rows?.map((r, i) => (
                  <tr key={i} className="border-t border-line">
                    {r.map((c, j) => (
                      <td key={j} className="num h-7 px-2 whitespace-nowrap text-fg">
                        {c ?? ""}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {p?.kind === "table" && p.truncated && (
          <p className="text-xs text-fg-3">
            Showing the first {p.rows?.length} of {p.total_rows} rows. Download the file for the rest.
          </p>
        )}
        {isPdf && (pdf ? <object data={pdf} type="application/pdf" aria-label="PDF preview" className="h-96 w-full rounded-md border border-line" /> : error ? <p className="text-sm text-danger">{error}</p> : <SkeletonRows rows={3} />)}
        {p?.kind === "none" && <p className="text-sm text-fg-2">{p.note}</p>}
        <div className="flex justify-end">
          <Button onClick={() => void api.download(`/artifacts/${doc.id}`, doc.filename)}>
            <Icon as={Download} /> Download
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
