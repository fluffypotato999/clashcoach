import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { SearchBar } from '../SearchBar';

describe('SearchBar', () => {
  it('renders input and button', () => {
    render(<SearchBar onSearch={vi.fn()} isLoading={false} />);
    expect(screen.getByPlaceholderText(/player tag/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /search/i })).toBeInTheDocument();
  });

  it('validates correct tag format', async () => {
    const onSearch = vi.fn();
    const user = userEvent.setup();
    render(<SearchBar onSearch={onSearch} isLoading={false} />);

    const input = screen.getByPlaceholderText(/player tag/i);
    await user.type(input, '2PP');
    await user.click(screen.getByRole('button', { name: /search/i }));

    expect(onSearch).toHaveBeenCalledWith('2PP');
    expect(screen.queryByText(/invalid tag/i)).not.toBeInTheDocument();
  });

  it('rejects invalid tag format', async () => {
    const onSearch = vi.fn();
    const user = userEvent.setup();
    render(<SearchBar onSearch={onSearch} isLoading={false} />);

    const input = screen.getByPlaceholderText(/player tag/i);
    await user.type(input, 'ZZZZZ');
    await user.click(screen.getByRole('button', { name: /search/i }));

    expect(onSearch).not.toHaveBeenCalled();
    expect(screen.getByText(/invalid tag format/i)).toBeInTheDocument();
  });

  it('rejects empty input', async () => {
    const onSearch = vi.fn();
    const user = userEvent.setup();
    render(<SearchBar onSearch={onSearch} isLoading={false} />);

    await user.click(screen.getByRole('button', { name: /search/i }));

    expect(onSearch).not.toHaveBeenCalled();
    expect(screen.getByText(/enter a player tag/i)).toBeInTheDocument();
  });

  it('calls onSearch with the trimmed tag', async () => {
    const onSearch = vi.fn();
    const user = userEvent.setup();
    render(<SearchBar onSearch={onSearch} isLoading={false} />);

    const input = screen.getByPlaceholderText(/player tag/i);
    await user.type(input, '#GRJCUV');
    await user.click(screen.getByRole('button', { name: /search/i }));

    expect(onSearch).toHaveBeenCalledWith('#GRJCUV');
  });

  it('shows loading state', () => {
    render(<SearchBar onSearch={vi.fn()} isLoading={true} />);
    const button = screen.getByRole('button');
    expect(button).toBeDisabled();
    // Input should also be disabled during loading
    expect(screen.getByPlaceholderText(/player tag/i)).toBeDisabled();
  });
});
