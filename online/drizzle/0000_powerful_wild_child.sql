CREATE TABLE `events` (
	`id` integer PRIMARY KEY AUTOINCREMENT NOT NULL,
	`room` text NOT NULL,
	`person` text NOT NULL,
	`stamp` integer NOT NULL,
	`method` text NOT NULL,
	`result` text NOT NULL,
	`reason` text NOT NULL
);
--> statement-breakpoint
CREATE INDEX `by_room_event` ON `events` (`room`,`id`);--> statement-breakpoint
CREATE TABLE `members` (
	`room` text NOT NULL,
	`user` text NOT NULL,
	PRIMARY KEY(`room`, `user`)
);
--> statement-breakpoint
CREATE TABLE `passes` (
	`id` text PRIMARY KEY NOT NULL,
	`room` text NOT NULL,
	`token` text NOT NULL,
	`visitor` text NOT NULL,
	`host` text NOT NULL,
	`purpose` text NOT NULL,
	`starts` integer NOT NULL,
	`ends` integer NOT NULL,
	`state` text NOT NULL,
	`created` integer NOT NULL
);
--> statement-breakpoint
CREATE UNIQUE INDEX `passes_token_unique` ON `passes` (`token`);--> statement-breakpoint
CREATE INDEX `by_room_created` ON `passes` (`room`,`created`);--> statement-breakpoint
CREATE TABLE `rooms` (
	`id` text PRIMARY KEY NOT NULL,
	`owner` text NOT NULL,
	`invite` text,
	`expires` integer
);
--> statement-breakpoint
CREATE UNIQUE INDEX `rooms_owner_unique` ON `rooms` (`owner`);--> statement-breakpoint
CREATE UNIQUE INDEX `rooms_invite_unique` ON `rooms` (`invite`);