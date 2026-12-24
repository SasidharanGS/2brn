import { expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import { CategoryChip, ChatComposer, Field, Input, Segmented } from '..'

// What a screen reader is told about the shared controls.
it('names the controls and says which are pressed', () => {
  render(<>
    <Field label="Model" hint="Any chat model."><Input /></Field>
    <ChatComposer value="" onChange={vi.fn()} onSubmit={vi.fn()} onStop={vi.fn()} loading={false} />
    <Segmented value="day" options={['day', 'week']} onChange={vi.fn()} />
    <CategoryChip label="work" active onClick={vi.fn()} />
    <CategoryChip label="research" active={false} onClick={vi.fn()} />
  </>)
  expect(screen.getByLabelText('Model')).toHaveAccessibleName('Model')
  expect(screen.getByLabelText('Ask your second brain')).toBeInTheDocument()
  for (const name of ['day', 'work']) expect(screen.getByRole('button', { name })).toHaveAttribute('aria-pressed', 'true')
  for (const name of ['week', 'research']) expect(screen.getByRole('button', { name })).toHaveAttribute('aria-pressed', 'false')
})
