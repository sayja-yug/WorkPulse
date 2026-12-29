import 'axios';

declare module 'axios' {
  interface AxiosRequestConfig {
    businessId?: string;
    _retry?: boolean;
    sessionScope?: string;
  }
}
