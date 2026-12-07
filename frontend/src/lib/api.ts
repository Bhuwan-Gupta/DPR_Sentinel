import { useEffect, useRef, useState } from "react";

export class ApiError extends Error {
  status: number;
  code?: string;
  resource?: string;

  constructor(message: string, status: number, code?: string, resource?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.resource = resource;
  }
}

export type ApiClient = <T>(path: string, options?: RequestInit) => Promise<T>;

export type RemoteState<T> = {
  path: string | null;
  data?: T;
  error?: string;
  statusCode?: number;
  errorCode?: string;
  loading: boolean;
};

function extractError(body: unknown, status: number): { message: string; code?: string; resource?: string } {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string") {
      return { message: detail };
    }
    if (detail && typeof detail === "object" && !Array.isArray(detail)) {
      const typed = detail as { detail?: unknown; code?: unknown; resource?: unknown };
      if (typeof typed.detail === "string") {
        return {
          message: typed.detail,
          code: typeof typed.code === "string" ? typed.code : undefined,
          resource: typeof typed.resource === "string" ? typed.resource : undefined,
        };
      }
    }
    if (Array.isArray(detail) && detail.length > 0) {
      const first = detail[0] as { msg?: unknown; loc?: unknown };
      if (typeof first?.msg === "string") {
        const loc = Array.isArray(first.loc) ? first.loc.join(".") : "";
        return { message: loc ? `${loc}: ${first.msg}` : first.msg, code: "validation_error" };
      }
    }
  }
  return { message: `Request failed (${status})` };
}

export function apiFor(token?: string): ApiClient {
  return async <T>(path: string, options?: RequestInit): Promise<T> => {
    const headers = new Headers(options?.headers);
    if (token) headers.set("Authorization", `Bearer ${token}`);
    const response = await fetch(`/api/v1${path}`, {
      ...options,
      headers,
      credentials: "same-origin",
      cache: "no-store",
    });

    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      const parsed = extractError(body, response.status);
      throw new ApiError(parsed.message, response.status, parsed.code, parsed.resource);
    }

    if (response.status === 204) {
      return undefined as T;
    }
    const text = await response.text();
    if (!text) {
      return undefined as T;
    }
    return JSON.parse(text) as T;
  };
}

export async function fetchAuthorizedBlob(url: string, token?: string): Promise<Blob> {
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(url, {
    headers,
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const parsed = extractError(body, response.status);
    throw new ApiError(parsed.message, response.status, parsed.code, parsed.resource);
  }
  return response.blob();
}

export type PollOption<T> = boolean | ((data: T | undefined, statusCode?: number) => boolean);

export function useRemote<T>(
  api: ApiClient,
  path: string | null,
  refresh: string | number = 0,
  poll: PollOption<T> = false,
): RemoteState<T> {
  const [result, setResult] = useState<RemoteState<T>>({ path: null, loading: false });
  const pollRef = useRef(poll);
  pollRef.current = poll;

  useEffect(() => {
    if (!path) {
      setResult({ path: null, loading: false });
      return;
    }
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;

    setResult((previous) =>
      previous.path === path
        ? { ...previous, loading: true }
        : { path, loading: true },
    );

    async function load() {
      let nextData: T | undefined;
      let nextStatus: number | undefined;
      try {
        const data = await api<T>(path!, { signal: controller.signal });
        nextData = data;
        if (!controller.signal.aborted) {
          setResult({ path, data, loading: false });
        }
      } catch (err) {
        const apiErr = err instanceof ApiError ? err : undefined;
        nextStatus = apiErr?.status;
        if (!controller.signal.aborted) {
          setResult({
            path,
            error: (err as Error).message,
            statusCode: apiErr?.status,
            errorCode: apiErr?.code,
            loading: false,
          });
        }
      } finally {
        if (!controller.signal.aborted) {
          const stopForError = nextStatus === 401 || nextStatus === 404 || nextStatus === 405 || nextStatus === 501;
          const shouldContinue =
            !stopForError &&
            (typeof pollRef.current === "function" ? pollRef.current(nextData, nextStatus) : pollRef.current);
          if (shouldContinue) {
            timer = setTimeout(load, 1400);
          }
        }
      }
    }

    void load();
    return () => {
      controller.abort();
      if (timer) clearTimeout(timer);
    };
  }, [api, path, refresh]);

  return result.path === path ? result : { path, loading: Boolean(path) };
}
