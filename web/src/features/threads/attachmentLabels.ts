import type { MessageKey, MessageParams } from '@/lib/i18n';

/** THR-413 v2 friendly type label from the filename extension. */
export function attachmentTypeLabel(
  t: (key: MessageKey, params?: MessageParams) => string, name: string,
): string {
  const dot = name.lastIndexOf('.');
  const ext = dot > 0 ? name.slice(dot + 1).toLowerCase() : '';
  const EXT = ext.toUpperCase();
  if (ext === 'md' || ext === 'markdown') return t('threads.attachment.type.markdown');
  if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(ext)) return t('threads.attachment.type.image', { ext: EXT });
  if (['mp4', 'webm', 'mov'].includes(ext)) return t('threads.attachment.type.video', { ext: EXT });
  if (['mp3', 'wav', 'ogg', 'm4a'].includes(ext)) return t('threads.attachment.type.audio', { ext: EXT });
  if (['zip', 'tar', 'gz', 'tgz', '7z'].includes(ext)) return t('threads.attachment.type.archive', { ext: EXT });
  if (ext && ext.length <= 5) return EXT;
  return t('threads.attachment.type.file');
}
