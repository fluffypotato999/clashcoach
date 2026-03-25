import { useState, type FormEvent } from 'react';
import { Input } from '@/components/ui/input';
import { Button } from '@/components/ui/button';
import { Search, Hash, Loader2 } from 'lucide-react';

const TAG_REGEX = /^#?[0289PYLQGRJCUV]+$/i;

interface SearchBarProps {
  onSearch: (tag: string) => void;
  isLoading: boolean;
  initialTag?: string;
}

export function SearchBar({ onSearch, isLoading, initialTag = '' }: SearchBarProps) {
  const [tag, setTag] = useState(initialTag);
  const [error, setError] = useState('');

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmed = tag.trim();
    if (!trimmed) {
      setError('Enter a player tag');
      return;
    }
    if (!TAG_REGEX.test(trimmed)) {
      setError('Invalid tag format. Tags only contain: 0289PYLQGRJCUV');
      return;
    }
    setError('');
    onSearch(trimmed);
  }

  return (
    <form onSubmit={handleSubmit} className="w-full max-w-md mx-auto">
      <div className="flex gap-2">
        <div className="relative flex-1">
          <Hash className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <Input
            type="text"
            placeholder="Player tag (e.g. 2PP)"
            value={tag}
            onChange={(e) => {
              setTag(e.target.value);
              if (error) setError('');
            }}
            className="pl-9 h-12 bg-secondary/50 border-border text-foreground placeholder:text-muted-foreground uppercase tracking-wider font-mono"
            disabled={isLoading}
          />
        </div>
        <Button
          type="submit"
          disabled={isLoading}
          className="h-12 px-6 bg-primary text-primary-foreground hover:bg-primary/90 font-semibold"
        >
          {isLoading ? (
            <Loader2 className="h-5 w-5 animate-spin" />
          ) : (
            <>
              <Search className="h-5 w-5 mr-2" />
              Search
            </>
          )}
        </Button>
      </div>
      {error && (
        <p className="text-destructive text-sm mt-2 text-left">{error}</p>
      )}
    </form>
  );
}
