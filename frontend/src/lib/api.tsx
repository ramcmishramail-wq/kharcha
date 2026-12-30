import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status = 0,
  ) {
    super(message);
  }
}

export async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, init);
  } catch (error) {
    if (init.signal?.aborted) throw error;
    throw new ApiError("Cannot reach the Kharcha server. Check that it is still running.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body && typeof body.detail === "string" ? body.detail : null;
    throw new ApiError(
      detail ?? `The server could not do that (error ${response.status}).`,
      response.status,
    );
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

interface Shared {
  version: number;
  changed: () => void;
  say: (message: string, action?: { label: string; run: () => void }) => void;
}

const SharedContext = createContext<Shared | null>(null);

function useShared(): Shared {
  const shared = useContext(SharedContext);
  if (!shared) throw new Error("useShared needs a SharedProvider above it");
  return shared;
}

interface Notice {
  id: number;
  message: string;
  action?: { label: string; run: () => void };
}

/** Holds the notice at the bottom of the screen and tells every page when data has changed. */
export function SharedProvider({ children }: { children: ReactNode }) {
  const [version, setVersion] = useState(0);
  const [notice, setNotice] = useState<Notice | null>(null);

  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(null), notice.action ? 12_000 : 5_000);
    return () => clearTimeout(timer);
  }, [notice]);

  const changed = useCallback(() => setVersion((v) => v + 1), []);
  const say = useCallback<Shared["say"]>(
    (message, action) => setNotice({ id: Date.now(), message, action }),
    [],
  );
  const shared = useMemo(() => ({ version, changed, say }), [version, changed, say]);

  return (
    <SharedContext.Provider value={shared}>
      {children}
      <div className="notice-area" role="status" aria-live="polite">
        {notice && (
          <div className="notice" key={notice.id}>
            <span>{notice.message}</span>
            {notice.action && (
              <button
                type="button"
                onClick={() => {
                  notice.action?.run();
                  setNotice(null);
                }}
              >
                {notice.action.label}
              </button>
            )}
            <button type="button" aria-label="Dismiss" onClick={() => setNotice(null)}>
              ×
            </button>
          </div>
        )}
      </div>
    </SharedContext.Provider>
  );
}

/** Load a path, and load it again whenever anything is saved. */
export function useData<T>(path: string | null): { data: T | null; error: string | null } {
  const { version } = useShared();
  const [state, setState] = useState<{ data: T | null; error: string | null }>({
    data: null,
    error: null,
  });

  useEffect(() => {
    if (path === null) return;
    const controller = new AbortController();
    request<T>(path, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setState({ data, error: null });
      })
      .catch((error: Error) => {
        // Old figures stay on screen, with the error above them.
        if (!controller.signal.aborted) setState((old) => ({ ...old, error: error.message }));
      });
    return () => controller.abort();
  }, [path, version]);

  return state;
}

/** Send a change, then refresh every page. Failures appear in the notice and return null. */
export function useSave() {
  const { changed, say } = useShared();
  return useCallback(
    async <T,>(method: string, path: string, body?: unknown): Promise<{ result: T } | null> => {
      const isForm = body instanceof FormData;
      try {
        const result = await request<T>(path, {
          method,
          headers: body === undefined || isForm ? {} : { "Content-Type": "application/json" },
          body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
        });
        changed();
        return { result };
      } catch (error) {
        say((error as Error).message);
        return null;
      }
    },
    [changed, say],
  );
}

export const useNotice = () => useShared().say;
