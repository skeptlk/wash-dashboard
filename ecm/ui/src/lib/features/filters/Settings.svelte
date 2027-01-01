<script lang="ts">
	import { ataOptions, type AtaCode } from '#lib/entities/trends/ata.js';
	import { defaultSettings } from '#lib/entities/trends/model.js';
	import { Button } from '#lib/shared/ui/button/index.js';
	import { Checkbox } from '#lib/shared/ui/checkbox/index.js';
	import * as Dialog from '#lib/shared/ui/dialog/index.js';
	import { Input } from '#lib/shared/ui/input/index.js';
	import { Label } from '#lib/shared/ui/label/index.js';

	let { settings = $bindable(), codes }: { settings: typeof defaultSettings; codes: AtaCode[] } = $props();
	let draft = $state({ ...defaultSettings });
	let open = $state(false);
	const groups = $derived(ataOptions(codes));
	const selected = $derived(draft.groups ?? groups.map((group) => group.name));

	function toggle(group: string, checked: boolean) {
		const next = checked ? [...selected, group] : selected.filter((name) => name !== group);
		draft.groups = next.length === groups.length ? null : next;
	}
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
	<Dialog.Content class="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
		<Dialog.Header>
			<Dialog.Title>Настройки трендов</Dialog.Title>
			<Dialog.Description>Сглаживание и отображение событий на графиках.</Dialog.Description>
		</Dialog.Header>
		<form
			class="grid gap-4"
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
			{#if draft.maintenance}
				<div class="min-w-0 border-t pt-3">
					<div class="mb-2 flex items-center justify-between">
						<span class="font-medium" id="ata-groups">Группы ATA</span>
						<Button
							variant="ghost"
							size="sm"
							onclick={() => (draft.groups = selected.length === groups.length ? [] : null)}
						>
							{selected.length === groups.length ? 'Снять все' : 'Выбрать все'}
						</Button>
					</div>
					<div
						role="group"
						aria-labelledby="ata-groups"
						class="grid max-h-[max(10rem,calc(100dvh-24rem))] gap-2 overflow-y-auto rounded-lg border p-3"
					>
						{#each groups as group, i (group.name)}
							<Label for={'ata-' + i} class="cursor-pointer items-start">
								<Checkbox
									id={'ata-' + i}
									aria-label={group.name}
									aria-describedby={'ata-codes-' + i}
									checked={selected.includes(group.name)}
									onCheckedChange={(checked: boolean) => toggle(group.name, checked)}
								/>
								<span class="grid gap-0.5 leading-4">
									<span class="flex items-center gap-1.5">
										{group.name}
										<span class="size-2 rounded-full bg-current {group.color}"></span>
									</span>
									<span id={'ata-codes-' + i} class="text-xs font-normal text-muted-foreground">
										{group.subtitle}
									</span>
								</span>
							</Label>
						{/each}
					</div>
					{#if !selected.length}
						<p class="mt-2 text-sm text-muted-foreground">Выберите хотя бы одну группу.</p>
					{/if}
				</div>
			{/if}
			<Dialog.Footer class="flex-row justify-end">
				<Button variant="outline" onclick={() => (draft = { ...defaultSettings })}>Сбросить</Button>
				<Button type="submit" disabled={draft.maintenance && !selected.length}>Применить</Button>
			</Dialog.Footer>
		</form>
	</Dialog.Content>
</Dialog.Root>
