export type Source = {
  index: number; chunk_id: string; file_name: string; page: number | null; text_snippet: string;
  kind?: 'sql'; sql?: string; columns?: string[]; rows?: (string | number | boolean | null)[][];
  row_count?: number; truncated?: boolean; queried_at?: string; elapsed_ms?: number;
};
export type Message = {
  id: number; role: 'user' | 'assistant'; content: string; sources: Source[];
  created_at: string; feedback: 'like' | 'dislike' | null; is_favorite: boolean;
};
export type Conversation = {
  id: string; title: string; created_at: string; updated_at: string; collection: string | null;
};
export type Detail = Conversation & { messages: Message[] };
export type Favorite = Message & { conversation_id: string; question: string; title: string };
export type Page<T> = { items: T[]; total: number; page: number; limit: number };
export type Turn = { conversation_id: string; request_id: string; elapsed_ms: number;
  user_message: Message; assistant_message: Message };

export class ApiError extends Error {
  constructor(message: string, public code: string, public requestId?: string) { super(message); }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;
  try {
    response = await fetch('/api/v1' + path, {
      ...init, headers: { ...(init.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }), ...init.headers },
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e;
    throw new ApiError('暂时无法连接服务，请检查后端是否正在运行。', 'CONNECTION_FAILED');
  }
  const data = await response.json().catch(() => null);
  if (response.status === 401 && data?.code === 'LOGIN_REQUIRED') window.dispatchEvent(new Event('account-expired'));
  if (!response.ok || data === null) {
    throw new ApiError(data?.message || '服务暂时不可用，请稍后重试。', data?.code || 'HTTP_ERROR', data?.request_id);
  }
  return data as T;
}

export function json(method: string, body: unknown): RequestInit {
  return { method, body: JSON.stringify(body) };
}

export const errorMessage = (e: unknown) => e instanceof Error ? e.message : '操作失败，请稍后重试。';
