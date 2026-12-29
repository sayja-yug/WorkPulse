/// <reference types="vite/client" />

declare module '*.webp?no-inline' {
  const url: string;
  export default url;
}

interface DialogOptions {
  title?: string;
  message?: string;
  confirmText?: string;
  cancelText?: string;
  type?: string;
}

interface Window {
  workpulseToast?: Record<'success' | 'error' | 'warning' | 'info', (message: string, title?: string) => void>;
  workpulseConfirm?: (options: DialogOptions) => Promise<boolean>;
  workpulsePrompt?: (options: DialogOptions & { defaultValue?: string; placeholder?: string }) => Promise<string | null>;
  workpulseAlert?: (options: DialogOptions & { buttonText?: string }) => Promise<void>;
}
