import './globals.css';
import './tracecroft.css';
import { getServerLocale } from '../lib/i18n-server';

export const metadata = {
  title: 'Tracecroft AI | Evidence-first incident investigation',
  description: 'Tracecroft AI investigates incidents across Kubernetes, telemetry and service context. Verify root causes with evidence and keep remediation behind explicit controls.'
};

export default async function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const locale = await getServerLocale();
  return (
    <html lang={locale}>
      <body>{children}</body>
    </html>
  );
}
