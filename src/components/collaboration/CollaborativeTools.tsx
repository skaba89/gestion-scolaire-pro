import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "@/api/client";
import { useAuth } from "@/contexts/AuthContext";
import { useTenant } from "@/contexts/TenantContext";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Users, BookOpen, MessageSquare, FileText, Clock, RefreshCw } from "lucide-react";
import { formatDistanceToNow } from "date-fns";
import { RealtimePresence } from "./RealtimePresence";
import { dateFnsLocale } from "@/lib/locale";
import { useTranslation } from "react-i18next";

// Realtime subscription disabled — migrated from supabase channel
// The collaborative-discussions realtime feed is no longer active.
// Data will refresh via manual refresh button or query invalidation.

export const CollaborativeTools = () => {
  const { t } = useTranslation();
  const { user } = useAuth();
  const { tenant } = useTenant();
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState("courses");

  // Fetch published courses for collaborative learning
  const { data: courses, isLoading: coursesLoading } = useQuery({
    queryKey: ["collaborative-courses", tenant?.id],
    queryFn: async () => {
      if (!tenant?.id) return [];

      const { data } = await apiClient.get<any[]>("/courses/", {
        params: {
          tenant_id: tenant.id,
          is_published: true,
          ordering: "-created_at",
          limit: 20,
        },
      });

      return data || [];
    },
    enabled: !!tenant?.id,
  });

  // Fetch course discussions
  const { data: discussions, isLoading: discussionsLoading } = useQuery({
    queryKey: ["recent-discussions", tenant?.id],
    queryFn: async () => {
      if (!tenant?.id) return [];

      const { data } = await apiClient.get<any[]>("/course-discussions/", {
        // Messages principaux seulement ; les plus récents d'abord (côté serveur).
        params: { top_level: true, limit: 10 },
      });

      return data || [];
    },
    enabled: !!tenant?.id,
  });

  // Fetch clubs
  const { data: clubs, isLoading: clubsLoading } = useQuery({
    queryKey: ["clubs", tenant?.id],
    queryFn: async () => {
      if (!tenant?.id) return [];

      const { data } = await apiClient.get<any[]>("/clubs/", {
        params: {
          tenant_id: tenant.id,
          is_active: true,
          ordering: "name",
        },
      });

      return data || [];
    },
    enabled: !!tenant?.id,
  });

  const handleRefresh = () => {
    queryClient.invalidateQueries({ queryKey: ["collaborative-courses"] });
    queryClient.invalidateQueries({ queryKey: ["recent-discussions"] });
    queryClient.invalidateQueries({ queryKey: ["clubs"] });
  };

  return (
    <Card className="h-full">
      <CardHeader className="pb-2">
        <div className="flex items-center justify-between">
          <CardTitle className="flex items-center gap-2">
            <Users className="w-5 h-5" />
            {t("collaboration.title")}
          </CardTitle>
          <div className="flex items-center gap-2">
            <RealtimePresence 
              channelName={`collaboration-${tenant?.id}`} 
              currentPage={activeTab}
              maxAvatars={3}
            />
            <Button aria-label={t("common.refresh")} variant="ghost" size="icon" onClick={handleRefresh}>
              <RefreshCw className="w-4 h-4" />
            </Button>
          </div>
        </div>
      </CardHeader>

      <CardContent>
        <Tabs value={activeTab} onValueChange={setActiveTab}>
          <TabsList className="w-full">
            <TabsTrigger value="courses" className="flex-1">{t("collaboration.courses")}</TabsTrigger>
            <TabsTrigger value="discussions" className="flex-1">{t("collaboration.discussions")}</TabsTrigger>
            <TabsTrigger value="clubs" className="flex-1">{t("collaboration.clubs")}</TabsTrigger>
          </TabsList>

          <TabsContent value="courses" className="mt-4">
            <ScrollArea className="h-[350px]">
              {coursesLoading ? (
                <div className="text-center py-8 text-muted-foreground">{t("collaboration.loading")}</div>
              ) : courses?.length === 0 ? (
                <div className="text-center py-8 text-muted-foreground">
                  <BookOpen className="w-10 h-10 mx-auto mb-2 opacity-50" />
                  <p>{t("collaboration.noCourse")}</p>
                </div>
              ) : (
                <div className="space-y-3">
                  {courses?.map((course: any) => (
                    <div key={course.id} className="p-4 border rounded-lg hover:bg-muted/50 transition-colors">
                      <h4 className="font-medium">{course.title}</h4>
                      <p className="text-sm text-muted-foreground line-clamp-2">{course.description}</p>
                      <div className="flex items-center gap-4 mt-2 text-xs text-muted-foreground">
                        {course.subjects && (
                          <Badge variant="secondary">{course.subjects.name}</Badge>
                        )}
                        <span className="flex items-center gap-1">
                          <Users className="w-3 h-3" />
                          {course.course_enrollments?.length || 0} inscrits
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </ScrollArea>
          </TabsContent>

          <TabsContent value="discussions" className="mt-4">
            <ScrollArea className="h-[350px]">
              {discussionsLoading ? (
                <div className="text-center py-8 text-muted-foreground">{t("collaboration.loading")}</div>
              ) : discussions?.length === 0 ? (
                <div className="text-center py-8 text-muted-foreground">
                  <MessageSquare className="w-10 h-10 mx-auto mb-2 opacity-50" />
                  <p>{t("collaboration.noDiscussion")}</p>
                </div>
              ) : (
                <div className="space-y-3">
                  {discussions?.map((disc: any) => (
                    <div key={disc.id} className="p-4 border rounded-lg">
                      <div className="flex items-center gap-2 text-sm">
                        <span className="font-medium">
                          {disc.author?.first_name} {disc.author?.last_name}
                        </span>
                        <span className="text-muted-foreground">•</span>
                        <span className="text-xs text-muted-foreground">
                          {formatDistanceToNow(new Date(disc.created_at), { addSuffix: true, locale: dateFnsLocale() })}
                        </span>
                      </div>
                      <p className="text-sm mt-1 line-clamp-2">{disc.content}</p>
                      {disc.course?.title && (
                        <Badge variant="outline" className="mt-2 text-xs">{disc.course.title}</Badge>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </ScrollArea>
          </TabsContent>

          <TabsContent value="clubs" className="mt-4">
            <ScrollArea className="h-[350px]">
              {clubsLoading ? (
                <div className="text-center py-8 text-muted-foreground">{t("collaboration.loading")}</div>
              ) : clubs?.length === 0 ? (
                <div className="text-center py-8 text-muted-foreground">
                  <Users className="w-10 h-10 mx-auto mb-2 opacity-50" />
                  <p>{t("collaboration.noClub")}</p>
                </div>
              ) : (
                <div className="space-y-3">
                  {clubs?.map((club: any) => (
                    <div key={club.id} className="p-4 border rounded-lg hover:bg-muted/50 transition-colors">
                      <h4 className="font-medium">{club.name}</h4>
                      <p className="text-sm text-muted-foreground line-clamp-2">{club.description}</p>
                      <div className="flex items-center gap-4 mt-2 text-xs text-muted-foreground">
                        {club.category && <Badge variant="secondary">{club.category}</Badge>}
                        <span className="flex items-center gap-1">
                          <Users className="w-3 h-3" />
                          {t("collaboration.members", { count: club.club_memberships?.length || 0 })}
                        </span>
                        {club.meeting_schedule && (
                          <span className="flex items-center gap-1">
                            <Clock className="w-3 h-3" />
                            {club.meeting_schedule}
                          </span>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </ScrollArea>
          </TabsContent>
        </Tabs>
      </CardContent>
    </Card>
  );
};
