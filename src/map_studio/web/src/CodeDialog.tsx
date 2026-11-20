import { useState } from 'react';
import type { CodeSnippet } from './api';
import { copyText } from './clipboard';

function CopyBlock({ label, text }: { label: string; text: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle');
  return (
    <div className="code-block">
      <div className="row">
        <strong>{label}</strong>
        <button className="active" onClick={async () => setState((await copyText(text)) ? 'copied' : 'failed')}>
          Copy
        </button>
        {state === 'copied' && <span>Copied.</span>}
        {state === 'failed' && (
          <span className="error-text">The browser blocked copying. Click the text, press Ctrl+A, then Ctrl+C.</span>
        )}
      </div>
      <textarea
        readOnly
        value={text}
        rows={Math.min(16, text.split('\n').length + 1)}
        onFocus={(e) => e.currentTarget.select()}
      />
    </div>
  );
}

export function CodeDialog({ snippet, onClose }: { snippet: CodeSnippet; onClose: () => void }) {
  return (
    <div className="backdrop" onClick={onClose}>
      <div className="dialog" onClick={(e) => e.stopPropagation()}>
        <CopyBlock label="Imports" text={snippet.imports} />
        <CopyBlock label="Poses" text={snippet.code} />
        <div className="row">
          <button onClick={onClose}>Close</button>
        </div>
      </div>
    </div>
  );
}
