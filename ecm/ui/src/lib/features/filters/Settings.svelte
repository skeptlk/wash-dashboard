<script lang="ts">
	import { Button } from '#lib/shared/ui/button/index.js';
	import { Checkbox } from '#lib/shared/ui/checkbox/index.js';
	import * as Dialog from '#lib/shared/ui/dialog/index.js';
	import { Input } from '#lib/shared/ui/input/index.js';
	import { Label } from '#lib/shared/ui/label/index.js';

	const defaults = { window: 15, maintenance: false, onwing: true, removed: false };
	let { settings = $bindable() }: { settings: typeof defaults } = $props();
	let draft = $state({ ...defaults });
	let open = $state(false);
</script>

<Dialog.Root
	bind:open
	onOpenChange={(show) => {
		if (show) draft = { ...settings };
	}}
>
	<Dialog.Trigger>
		{#snippet child({ props })}
			<Button {...props} variant="outline" class="justify-self-start">Настройки трендов</Button>
		{/snippet}
	</Dialog.Trigger>
	<Dialog.Content>
		<Dialog.Header>
			<Dialog.Title>Настройки трендов</Dialog.Title>
			<Dialog.Description>Сглаживание и отображение событий на графиках.</Dialog.Description>
		</Dialog.Header>
		<form
			class="grid gap-6"
			onsubmit={(e) => {
				e.preventDefault();
				settings = { ...draft };
				open = false;
			}}
		>
			<div class="grid gap-2">
				<Label for="smoothing">Уровень сглаживания</Label>
				<Input id="smoothing" type="number" required min={1} max={1000} bind:value={draft.window} />
			</div>
			<div class="flex items-center gap-2">
				<Checkbox id="removed" bind:checked={draft.removed} />
				<Label for="removed">Отобразить снятые двигатели</Label>
			</div>
			<div class="flex items-center gap-2">
				<Checkbox id="maintenance" bind:checked={draft.maintenance} />
				<Label for="maintenance">Показывать метки ТО</Label>
			</div>
			<div class="flex items-center gap-2">
				<Checkbox id="onwing" bind:checked={draft.onwing} />
				<Label for="onwing">Показывать снятия и установки двигателей</Label>
			</div>
			<Dialog.Footer>
				<Button variant="outline" onclick={() => (draft = { ...defaults })}>Сбросить</Button>
				<Button type="submit">Применить</Button>
			</Dialog.Footer>
		</form>
	</Dialog.Content>
</Dialog.Root>
