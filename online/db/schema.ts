import { sqliteTable, integer, text, primaryKey, index } from "drizzle-orm/sqlite-core";

export const rooms=sqliteTable("rooms",{
  id:text("id").primaryKey(), owner:text("owner").notNull().unique(),
  invite:text("invite").unique(), expires:integer("expires")
});
export const members=sqliteTable("members",{
  room:text("room").notNull(), user:text("user").notNull()
},t=>[primaryKey({columns:[t.room,t.user]})]);
export const passes=sqliteTable("passes",{
  id:text("id").primaryKey(), room:text("room").notNull(),
  token:text("token").notNull().unique(), visitor:text("visitor").notNull(),
  host:text("host").notNull(), purpose:text("purpose").notNull(),
  starts:integer("starts").notNull(), ends:integer("ends").notNull(),
  state:text("state").notNull(), created:integer("created").notNull()
},t=>[index("by_room_created").on(t.room,t.created)]);
export const events=sqliteTable("events",{
  id:integer("id").primaryKey({autoIncrement:true}), room:text("room").notNull(),
  person:text("person").notNull(), stamp:integer("stamp").notNull(),
  method:text("method").notNull(), result:text("result").notNull(), reason:text("reason").notNull()
},t=>[index("by_room_event").on(t.room,t.id)]);
